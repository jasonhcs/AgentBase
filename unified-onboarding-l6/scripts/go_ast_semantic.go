// go_ast_semantic.go: Pure Go stdlib compiler-grade AST analyzer (zero external dependencies).
// Extracts exact multi-line function/method arities, interface method candidates, HTTP route literals,
// 1-hop error-remapping helpers (errors.Is / WithCause / Wrap), and bare swallowed errors (`_ = call()`).
package main

import (
	"encoding/json"
	"flag"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

type Call struct {
	Name string `json:"name"`
	Line int    `json:"line"`
}

type Issue struct {
	File   string `json:"file"`
	Line   int    `json:"line"`
	Reason string `json:"reason"`
}

type FuncSig struct {
	Calls      []Call `json:"calls,omitempty"`
	Assertions []int  `json:"assertions,omitempty"`

	Pkg          string `json:"pkg"`
	RelDir       string `json:"rel_dir"`
	File         string `json:"file"`
	Line         int    `json:"line"`
	EndLine      int    `json:"end_line"`
	Receiver     string `json:"receiver,omitempty"`
	Name         string `json:"name"`
	ParamCount   int    `json:"param_count"`
	IsVariadic   bool   `json:"is_variadic"`
	ReturnsError bool   `json:"returns_error"`
}

type InterfaceDef struct {
	Pkg     string   `json:"pkg"`
	RelDir  string   `json:"rel_dir"`
	File    string   `json:"file"`
	Line    int      `json:"line"`
	Name    string   `json:"name"`
	Methods []string `json:"methods"`
}

type InterfaceImpl struct {
	Interface   string   `json:"interface"`
	IfaceFile   string   `json:"iface_file"`
	Implementer string   `json:"implementer"`
	ImplFile    string   `json:"impl_file"`
	Methods     []string `json:"methods"`
}

type RouteEntry struct {
	File   string `json:"file"`
	Line   int    `json:"line"`
	Method string `json:"method"`
	Path   string `json:"path"`
	InFunc string `json:"in_func"`
}

type ErrorBoundary struct {
	File   string   `json:"file"`
	Line   int      `json:"line"`
	Func   string   `json:"func"`
	Kind   string   `json:"kind"` // "error_remap_helper" or "swallowed_error"
	Detail []string `json:"detail"`
}

type SemanticReport struct {
	Tests      []FuncSig       `json:"tests"`
	Types      []FuncSig       `json:"definitions"`
	Unresolved []Issue         `json:"unresolved"`
	Candidates []InterfaceImpl `json:"interface_candidates"`

	GoFilesParsed   int             `json:"go_files_parsed"`
	Functions       []FuncSig       `json:"functions"`
	Interfaces      []InterfaceDef  `json:"interfaces"`
	Implementations []InterfaceImpl `json:"implementations"`
	Routes          []RouteEntry    `json:"routes"`
	ErrorBoundaries []ErrorBoundary `json:"error_boundaries"`
}

var skipDirs = map[string]bool{
	".git":         true,
	"node_modules": true,
	"vendor":       true,
	"dist":         true,
	"build":        true,
	".dev-tmp":     true,
	"bin":          true,
	"Pods":         true,
	".gradle":      true,
}

var routeMethodNames = map[string]bool{
	"Handle": true, "HandleFunc": true, "PathPrefix": true, "Path": true,
	"GET": true, "POST": true, "PUT": true, "DELETE": true, "PATCH": true, "Any": true,
}

func exprTypeName(expr ast.Expr) string {
	switch t := expr.(type) {
	case *ast.Ident:
		return t.Name
	case *ast.StarExpr:
		return exprTypeName(t.X)
	case *ast.IndexExpr:
		return exprTypeName(t.X)
	case *ast.IndexListExpr:
		return exprTypeName(t.X)
	case *ast.SelectorExpr:
		return exprTypeName(t.X) + "." + t.Sel.Name
	default:
		return ""
	}
}

func countParams(fl *ast.FieldList) (int, bool) {
	if fl == nil || len(fl.List) == 0 {
		return 0, false
	}
	total := 0
	variadic := false
	for i, field := range fl.List {
		n := len(field.Names)
		if n == 0 {
			n = 1
		}
		total += n
		if i == len(fl.List)-1 {
			if _, ok := field.Type.(*ast.Ellipsis); ok {
				variadic = true
			}
		}
	}
	return total, variadic
}

func hasErrorReturn(fl *ast.FieldList) bool {
	if fl == nil {
		return false
	}
	for _, f := range fl.List {
		if id, ok := f.Type.(*ast.Ident); ok && id.Name == "error" {
			return true
		}
	}
	return false
}

func callName(expr ast.Expr) string {
	switch fn := expr.(type) {
	case *ast.Ident:
		return fn.Name
	case *ast.SelectorExpr:
		if pkg, ok := fn.X.(*ast.Ident); ok {
			return pkg.Name + "." + fn.Sel.Name
		}
		return fn.Sel.Name
	default:
		return ""
	}
}

// Conservative subset. Receiver/package identity and basic parameter/result
// types must agree. Embeddings, constraints and named types need go/types.
func basicSignature(fn *ast.FuncType) string {
	var b strings.Builder
	for _, list := range []*ast.FieldList{fn.Params, fn.Results} {
		b.WriteByte('|')
		if list == nil {
			continue
		}
		for _, f := range list.List {
			id, ok := f.Type.(*ast.Ident)
			if !ok || id.Obj != nil {
				return ""
			}
			switch id.Name {
			case "string", "int", "bool", "error", "int64", "uint", "float64", "byte":
			default:
				return ""
			}
			for i := 0; i < len(f.Names) || i == 0; i++ {
				b.WriteString(id.Name + ",")
			}
		}
	}
	return b.String()
}

func main() {
	repoFlag := flag.String("repo", ".", "Repository root directory")
	fromList := flag.Bool("files-stdin", false, "restrict to JSON array of admitted files")
	flag.Parse()

	root, err := filepath.Abs(*repoFlag)
	if err != nil {
		os.Exit(1)
	}

	fset := token.NewFileSet()
	allowed := map[string]bool{}
	if *fromList {
		var files []string
		if json.NewDecoder(os.Stdin).Decode(&files) != nil {
			os.Exit(2)
		}
		for _, f := range files {
			allowed[f] = true
		}
	}
	report := SemanticReport{
		Types: []FuncSig{}, Tests: []FuncSig{}, Candidates: []InterfaceImpl{}, Unresolved: []Issue{},
		Functions:       []FuncSig{},
		Interfaces:      []InterfaceDef{},
		Implementations: []InterfaceImpl{},
		Routes:          []RouteEntry{},
		ErrorBoundaries: []ErrorBoundary{},
	}

	typeMethods := map[string]map[string]string{}
	signatures := map[string]map[string]string{}
	typeFile := map[string]string{}

	_ = filepath.WalkDir(root, func(path string, d os.DirEntry, walkErr error) error {
		if walkErr != nil {
			report.Unresolved = append(report.Unresolved, Issue{Reason: "walk_error"})
			return nil
		}
		rel, relErr := filepath.Rel(root, path)
		if relErr != nil {
			return nil
		}
		relSlash := filepath.ToSlash(rel)
		if d.IsDir() {
			name := d.Name()
			if skipDirs[name] {
				return filepath.SkipDir
			}
			return nil
		}
		isTest := strings.HasSuffix(path, "_test.go")
		if !d.Type().IsRegular() || !strings.HasSuffix(path, ".go") || (*fromList && !allowed[relSlash]) {
			return nil
		}

		fileAst, parseErr := parser.ParseFile(fset, path, nil, 0)
		if parseErr != nil {
			report.Unresolved = append(report.Unresolved, Issue{relSlash, 0, "parse_error"})
			return nil
		}
		if !isTest {
			report.GoFilesParsed++
		}
		pkgName := fileAst.Name.Name
		relDir := filepath.ToSlash(filepath.Dir(rel))
		if relDir == "." {
			relDir = ""
		}

		for _, decl := range fileAst.Decls {
			switch node := decl.(type) {
			case *ast.GenDecl:
				if isTest {
					continue
				}
				if node.Tok == token.CONST || node.Tok == token.VAR {
					for _, spec := range node.Specs {
						if vs, ok := spec.(*ast.ValueSpec); ok {
							for _, id := range vs.Names {
								if id.Name != "_" {
									report.Types = append(report.Types, FuncSig{Pkg: pkgName, RelDir: relDir, File: relSlash, Name: id.Name, Line: fset.Position(vs.Pos()).Line, EndLine: fset.Position(vs.End()).Line})
								}
							}
						}
					}
				}
				if node.Tok != token.TYPE {
					continue
				}
				for _, spec := range node.Specs {
					ts, ok := spec.(*ast.TypeSpec)
					if !ok {
						continue
					}
					report.Types = append(report.Types, FuncSig{Pkg: pkgName, RelDir: relDir, File: relSlash, Name: ts.Name.Name, Line: fset.Position(ts.Pos()).Line, EndLine: fset.Position(ts.End()).Line})
					if iface, ok := ts.Type.(*ast.InterfaceType); ok && iface.Methods != nil {
						var mnames []string
						sigs := map[string]string{}
						signatures[relSlash+":"+ts.Name.Name] = sigs
						for _, m := range iface.Methods.List {
							if fn, isFn := m.Type.(*ast.FuncType); isFn && len(m.Names) > 0 {
								for _, id := range m.Names {
									sigs[id.Name] = basicSignature(fn)
									mnames = append(mnames, id.Name)
								}
							}
						}
						if len(mnames) != len(iface.Methods.List) {
							sigs["?"] = ""
						}
						if len(mnames) > 0 {
							sort.Strings(mnames)
							report.Interfaces = append(report.Interfaces, InterfaceDef{
								Pkg:     pkgName,
								RelDir:  relDir,
								File:    relSlash,
								Line:    fset.Position(ts.Pos()).Line,
								Name:    ts.Name.Name,
								Methods: mnames,
							})
						}
					}
				}

			case *ast.FuncDecl:
				recvType := ""
				if node.Recv != nil && len(node.Recv.List) > 0 {
					recvType = exprTypeName(node.Recv.List[0].Type)
				}
				pCount, isVar := countParams(node.Type.Params)
				retErr := hasErrorReturn(node.Type.Results)
				startLn := fset.Position(node.Pos()).Line
				endLn := fset.Position(node.End()).Line

				if !isTest && recvType != "" {
					key := relDir + ":" + pkgName + "." + recvType
					if typeMethods[key] == nil {
						typeMethods[key] = map[string]string{}
						typeFile[key] = relSlash
					}
					typeMethods[key][node.Name.Name] = basicSignature(node.Type)
				}

				sig := FuncSig{
					Pkg:          pkgName,
					RelDir:       relDir,
					File:         relSlash,
					Line:         startLn,
					EndLine:      endLn,
					Receiver:     recvType,
					Name:         node.Name.Name,
					ParamCount:   pCount,
					IsVariadic:   isVar,
					ReturnsError: retErr}
				if node.Body != nil {
					ast.Inspect(node.Body, func(n ast.Node) bool {
						if call, ok := n.(*ast.CallExpr); ok {
							cn := callName(call.Fun)
							ln := fset.Position(call.Pos()).Line
							if cn != "" {
								sig.Calls = append(sig.Calls, Call{cn, ln})
							}
							if isTest && (strings.HasPrefix(cn, "assert.") || strings.HasPrefix(cn, "require.") || cn == "t.Fatalf" || cn == "t.Fatal" || cn == "t.Error" || cn == "t.Errorf" || cn == "t.Fail" || cn == "t.FailNow") {
								sig.Assertions = append(sig.Assertions, ln)
							}
						}
						return true
					})
				}
				if isTest {
					if strings.HasPrefix(sig.Name, "Test") {
						report.Tests = append(report.Tests, sig)
					}
					continue
				}
				report.Functions = append(report.Functions, sig)

				if node.Body == nil {
					continue
				}

				funcLabel := node.Name.Name
				if recvType != "" {
					funcLabel = "(" + recvType + ")." + node.Name.Name
				}

				remapSet := map[string]bool{}
				ast.Inspect(node.Body, func(n ast.Node) bool {
					switch st := n.(type) {
					case *ast.CallExpr:
						cn := callName(st.Fun)
						// Route detection
						sel := cn
						if idx := strings.LastIndex(cn, "."); idx >= 0 {
							sel = cn[idx+1:]
						}
						if routeMethodNames[sel] && len(st.Args) >= 1 {
							before := len(report.Routes)
							if lit, ok := st.Args[0].(*ast.BasicLit); ok && lit.Kind == token.STRING {
								unq, uerr := strconv.Unquote(lit.Value)
								if uerr == nil && strings.HasPrefix(unq, "/") && len(unq) > 1 {
									report.Routes = append(report.Routes, RouteEntry{
										File:   relSlash,
										Line:   fset.Position(st.Pos()).Line,
										Method: sel,
										Path:   unq,
										InFunc: funcLabel,
									})
								}
							}
							if before == len(report.Routes) {
								argument := exprTypeName(st.Args[0])
								report.Unresolved = append(report.Unresolved, Issue{relSlash, fset.Position(st.Pos()).Line, "nonliteral_or_unrecognized_route: " + cn + "(" + argument + ")"})
							}
						}
						// Error helper remap detection
						if cn == "errors.Is" || cn == "errors.As" ||
							cn == "errorcode.WithCause" || cn == "errorcode.Wrap" ||
							cn == "errorcode.Errorf" {
							detail := cn
							for _, arg := range st.Args {
								switch av := arg.(type) {
								case *ast.SelectorExpr:
									if xid, ok := av.X.(*ast.Ident); ok {
										detail += "(" + xid.Name + "." + av.Sel.Name + ")"
									}
								case *ast.Ident:
									if strings.HasPrefix(av.Name, "Err") {
										detail += "(" + av.Name + ")"
									}
								}
							}
							remapSet[detail] = true
						}

					case *ast.AssignStmt:
						// Detect `_ = someCall(...)` bare blank assignment of single call result
						if len(st.Lhs) == 1 && len(st.Rhs) == 1 {
							if id, ok := st.Lhs[0].(*ast.Ident); ok && id.Name == "_" {
								if ce, ok := st.Rhs[0].(*ast.CallExpr); ok {
									cn := callName(ce.Fun)
									// Ignore standard benign Writer/Closer/Hash writes
									if !strings.HasSuffix(cn, "Write") && !strings.HasSuffix(cn, "WriteString") &&
										!strings.HasSuffix(cn, "Close") && !strings.HasSuffix(cn, "Fprintf") &&
										!strings.HasSuffix(cn, "Fprintln") {
										report.ErrorBoundaries = append(report.ErrorBoundaries, ErrorBoundary{
											File:   relSlash,
											Line:   fset.Position(st.Pos()).Line,
											Func:   funcLabel,
											Kind:   "swallowed_blank_assign",
											Detail: []string{"_ = " + cn + "(...)"},
										})
									}
								}
							}
						}

					case *ast.IfStmt:
						// Detect empty `if err != nil {}` block
						if st.Body != nil && len(st.Body.List) == 0 && st.Else == nil {
							report.ErrorBoundaries = append(report.ErrorBoundaries, ErrorBoundary{
								File:   relSlash,
								Line:   fset.Position(st.Pos()).Line,
								Func:   funcLabel,
								Kind:   "empty_if_block",
								Detail: []string{"empty conditional body"},
							})
						}
					}
					return true
				})

				if retErr && len(remapSet) >= 2 {
					var details []string
					for k := range remapSet {
						details = append(details, k)
					}
					sort.Strings(details)
					report.ErrorBoundaries = append(report.ErrorBoundaries, ErrorBoundary{
						File:   relSlash,
						Line:   startLn,
						Func:   funcLabel,
						Kind:   "error_remap_helper",
						Detail: details,
					})
				}
			}
		}
		return nil
	})

	// Preserve name-only matches separately. Stable order for shard receipts.
	for _, iface := range report.Interfaces {
		if len(iface.Methods) == 0 {
			continue
		}
		ifaceFull := iface.Pkg + "." + iface.Name
		keys := []string{}
		for k := range typeMethods {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, tKey := range keys {
			mset := typeMethods[tKey]
			sigs := signatures[iface.File+":"+iface.Name]
			proven := strings.HasPrefix(tKey, iface.RelDir+":"+iface.Pkg+".") && len(sigs) == len(iface.Methods)
			if len(mset) < len(iface.Methods) {
				continue
			}
			allMatch := true
			for _, reqM := range iface.Methods {
				if sig, ok := mset[reqM]; !ok {
					allMatch = false
					break
				} else if sig == "" || sig != sigs[reqM] {
					proven = false
				}
			}
			if allMatch {
				cleanType := tKey
				if idx := strings.Index(tKey, ":"); idx >= 0 {
					cleanType = tKey[idx+1:]
				}
				pair := InterfaceImpl{
					Interface:   ifaceFull,
					IfaceFile:   iface.File,
					Implementer: cleanType,
					ImplFile:    typeFile[tKey],
					Methods:     iface.Methods,
				}
				if proven {
					report.Implementations = append(report.Implementations, pair)
				} else {
					report.Candidates = append(report.Candidates, pair)
				}
			}
		}
	}
	enc := json.NewEncoder(os.Stdout)
	_ = enc.Encode(report)
}
