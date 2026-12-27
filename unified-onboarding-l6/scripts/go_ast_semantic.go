// go_ast_semantic.go: Pure Go stdlib compiler-grade AST analyzer (zero external dependencies).
// Extracts exact multi-line function/method arities, interface satisfaction pairs, HTTP/RPC routes,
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

type FuncSig struct {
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

func main() {
	repoFlag := flag.String("repo", ".", "Repository root directory")
	maxFuncs := flag.Int("max-funcs", 5000, "Maximum function signatures to emit")
	flag.Parse()

	root, err := filepath.Abs(*repoFlag)
	if err != nil {
		os.Exit(1)
	}

	fset := token.NewFileSet()
	report := SemanticReport{
		Functions:       []FuncSig{},
		Interfaces:      []InterfaceDef{},
		Implementations: []InterfaceImpl{},
		Routes:          []RouteEntry{},
		ErrorBoundaries: []ErrorBoundary{},
	}

	typeMethods := map[string]map[string]bool{}
	typeFile := map[string]string{}

	_ = filepath.WalkDir(root, func(path string, d os.DirEntry, walkErr error) error {
		if walkErr != nil {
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
			if strings.HasSuffix(relSlash, "static/team_agent_context/ue") ||
				strings.HasSuffix(relSlash, "static/team_agent_context/godot") ||
				strings.HasPrefix(relSlash, "packages/ue-tools") {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
			return nil
		}

		fileAst, parseErr := parser.ParseFile(fset, path, nil, 0)
		if parseErr != nil {
			return nil
		}
		report.GoFilesParsed++
		pkgName := fileAst.Name.Name
		relDir := filepath.ToSlash(filepath.Dir(rel))
		if relDir == "." {
			relDir = ""
		}

		for _, decl := range fileAst.Decls {
			switch node := decl.(type) {
			case *ast.GenDecl:
				if node.Tok != token.TYPE {
					continue
				}
				for _, spec := range node.Specs {
					ts, ok := spec.(*ast.TypeSpec)
					if !ok {
						continue
					}
					if iface, ok := ts.Type.(*ast.InterfaceType); ok && iface.Methods != nil {
						var mnames []string
						for _, m := range iface.Methods.List {
							if _, isFn := m.Type.(*ast.FuncType); isFn && len(m.Names) > 0 {
								for _, id := range m.Names {
									mnames = append(mnames, id.Name)
								}
							}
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

				if recvType != "" {
					key := relDir + ":" + pkgName + "." + recvType
					if typeMethods[key] == nil {
						typeMethods[key] = map[string]bool{}
						typeFile[key] = relSlash
					}
					typeMethods[key][node.Name.Name] = true
				}

				if len(report.Functions) < *maxFuncs {
					report.Functions = append(report.Functions, FuncSig{
						Pkg:          pkgName,
						RelDir:       relDir,
						File:         relSlash,
						Line:         startLn,
						EndLine:      endLn,
						Receiver:     recvType,
						Name:         node.Name.Name,
						ParamCount:   pCount,
						IsVariadic:   isVar,
						ReturnsError: retErr,
					})
				}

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

	// Match interface implementations (for interfaces with >=1 method, cap total pairs at 300)
	for _, iface := range report.Interfaces {
		if len(iface.Methods) == 0 {
			continue
		}
		ifaceFull := iface.Pkg + "." + iface.Name
		for tKey, mset := range typeMethods {
			if len(mset) < len(iface.Methods) {
				continue
			}
			allMatch := true
			for _, reqM := range iface.Methods {
				if !mset[reqM] {
					allMatch = false
					break
				}
			}
			if allMatch {
				cleanType := tKey
				if idx := strings.Index(tKey, ":"); idx >= 0 {
					cleanType = tKey[idx+1:]
				}
				report.Implementations = append(report.Implementations, InterfaceImpl{
					Interface:   ifaceFull,
					IfaceFile:   iface.File,
					Implementer: cleanType,
					ImplFile:    typeFile[tKey],
					Methods:     iface.Methods,
				})
				if len(report.Implementations) >= 300 {
					break
				}
			}
		}
		if len(report.Implementations) >= 300 {
			break
		}
	}

	enc := json.NewEncoder(os.Stdout)
	_ = enc.Encode(report)
}
