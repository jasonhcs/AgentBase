// Inspect the sealed test and production files without executing either.
// The supported contract is a direct call with explicit inputs, immediately
// followed by a positive result check. Anything more complex stays unverified.
package main

import (
	"bytes"
	"encoding/json"
	"go/ast"
	"go/build"
	"go/format"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
)

var files = token.NewFileSet()

func check(ok bool) {
	if !ok {
		os.Exit(1)
	}
}

func text(node ast.Node) string {
	var b bytes.Buffer
	check(format.Node(&b, files, node) == nil)
	return b.String()
}

func line(node ast.Node) int { return files.PositionFor(node.Pos(), false).Line }

func declaration(path, name string) (*ast.File, *ast.FuncDecl) {
	selected, err := build.Default.MatchFile(filepath.Dir(path), filepath.Base(path))
	check(err == nil && selected)
	file, err := parser.ParseFile(files, path, nil, 0)
	check(err == nil)
	for _, decl := range file.Decls {
		fn, ok := decl.(*ast.FuncDecl)
		if ok && fn.Recv == nil && fn.Name.Name == name && fn.Body != nil {
			return file, fn
		}
	}
	os.Exit(1)
	return nil, nil
}

func main() {
	testFile, test := declaration(os.Args[3], os.Args[1])
	prodFile, target := declaration(os.Args[4], os.Args[2])
	check(testFile.Name.Name == prodFile.Name.Name)
	stmt := test.Body.List
	check(len(stmt) >= 2)
	assign := stmt[0].(*ast.AssignStmt)
	check(assign.Tok == token.DEFINE && len(assign.Lhs) == 1 && len(assign.Rhs) == 1)
	result := assign.Lhs[0].(*ast.Ident).Name
	call := assign.Rhs[0].(*ast.CallExpr)
	check(call.Fun.(*ast.Ident).Name == target.Name.Name)
	var args []string
	for _, arg := range call.Args {
		switch a := arg.(type) {
		case *ast.Ident:
			check(a.Name == "nil" || a.Name == "true" || a.Name == "false")
		case *ast.BasicLit:
			check(a.Kind == token.INT || a.Kind == token.STRING)
		case *ast.CallExpr:
			check(text(a.Fun) == "errors.New" && len(a.Args) == 1 && a.Args[0].(*ast.BasicLit).Kind == token.STRING)
			standard := false
			for _, imp := range testFile.Imports {
				if imp.Path.Value == "\"errors\"" && imp.Name == nil {
					standard = true
				}
			}
			check(standard)
		default:
			check(false)
		}
		args = append(args, text(arg))
	}
	guard := stmt[1].(*ast.IfStmt)
	check(guard.Init == nil && guard.Else == nil && len(guard.Body.List) == 1)
	cond := guard.Cond.(*ast.BinaryExpr)
	check(cond.Op == token.LOR && text(cond.X) == result+" == nil")
	cmp := cond.Y.(*ast.BinaryExpr)
	check(cmp.Op == token.NEQ && text(cmp.X) != text(cmp.Y))
	switch value := cmp.X.(type) {
	case *ast.SelectorExpr:
		check(text(value.X) == result)
	case *ast.CallExpr:
		check(len(value.Args) == 1 && text(value.Args[0]) == result)
	default:
		check(false)
	}
	switch want := cmp.Y.(type) {
	case *ast.SelectorExpr:
		check(want.X.(*ast.Ident).Name != result)
	case *ast.BasicLit:
		check(want.Kind == token.INT || want.Kind == token.STRING)
	default:
		check(false)
	}
	fatal := guard.Body.List[0].(*ast.ExprStmt).X.(*ast.CallExpr)
	check(text(fatal.Fun) == "t.Fatal" || text(fatal.Fun) == "t.Fatalf")
	var names []*ast.Ident
	for _, field := range target.Type.Params.List {
		names = append(names, field.Names...)
	}
	check(len(names) == len(args))
	var derefs []int
	ast.Inspect(target.Body, func(n ast.Node) bool {
		if d, ok := n.(*ast.StarExpr); ok {
			id, simple := d.X.(*ast.Ident)
			for i, param := range names {
				if simple && args[i] == "nil" && id.Obj != nil && id.Obj == param.Obj {
					derefs = append(derefs, line(d))
				}
			}
		}
		return true
	})
	json.NewEncoder(os.Stdout).Encode(map[string]any{
		"call_line": line(call), "inputs": args, "guard": text(guard.Cond),
		"assertion_line": line(fatal), "derefs": derefs, "entry": line(target.Body),
	})
}
