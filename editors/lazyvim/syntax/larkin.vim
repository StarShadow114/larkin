" Vim syntax file for the Larkin programming language.
"
" Language:   Larkin (.lk)
" Maintainer: Larkin Language Team
" Install:    copy to ~/.config/nvim/syntax/larkin.vim (or use the
"             editors/lazyvim plugin directory on 'runtimepath').
"
" Covers v0.1 + v0.2 + v0.2.2 + v0.2.3 + v0.2.4: keywords (including
" and/or/not, do/until, guard, defer, is, team/together/share, move), the `as?` safe
" cast, `is not` / `not is` type tests,
" type keywords, @attributes, # directives and #![inner attributes], shebang
" lines, strings/chars with escapes, decimal, long (123L), hex and binary
" numbers, comments, operators, functions, user types, stdlib modules, builtins,
" error kinds (E/W/R) and CustomError, plus the 0.2.4 formal-release syntax
" completed in the 0.2.5 editor wrap-up (`fn(...) { ... }` lambdas and
" `fn(Int) -> Int` function types, `::<T>` turbofish, `&mut` borrows and `move`
" ownership; the `task` config DSL has its own syntax file).
" `repeat` is intentionally NOT a keyword
" (it remains an ordinary function name).

if exists("b:current_syntax")
  finish
endif

syn case match
syn sync fromstart

" ---------------------------------------------------------------------------
" Comments (defined first so the `#` directives below take precedence).
" Covers `#` line comments, `//` line comments, `///` doc comments and
" `/* */` block comments.  `///` is defined last so it wins over `//` at the
" same start position (Vim uses the last matching rule).
" ---------------------------------------------------------------------------
syn match   larkinLineComment   /#.*$/ contains=@Spell
syn region  larkinBlockComment  start="/\*" end="\*/" contains=@Spell
syn match   larkinSlashComment  /\/\/.*$/ contains=@Spell
syn match   larkinDocComment    /\/\/\/.*$/ contains=@Spell

" ---------------------------------------------------------------------------
" Shebang, compiler directives and attributes
" ---------------------------------------------------------------------------
syn match   larkinShebang    /^#!.*$/
syn match   larkinDirective  /#!\[[^\]]*\]/
syn match   larkinDirective  /^\s*#\[[^\]]*\]/
syn match   larkinDirective  /#[A-Za-z_][A-Za-z0-9_]*\s*(/
syn match   larkinAttribute  /@[A-Za-z_][A-Za-z0-9_]*/

" ---------------------------------------------------------------------------
" Strings, characters and escapes
" ---------------------------------------------------------------------------
syn region  larkinString  start=/"/ skip=/\\./ end=/"/ contains=larkinEscape
syn region  larkinChar    start=/'/ skip=/\\./ end=/'/ contains=larkinEscape
syn match   larkinEscape  /\\[nrt0\\'"aAbBfFuUx]/ contained

" 0.2.5-PreRelease1 string interpolation: $"text {expr}".
syn region  larkinInterpolation start=/\$"/ skip=/\\./ end=/"/ contains=larkinInterpolationExpr
syn match   larkinInterpolationExpr /{[^}]*}/ contained

" ---------------------------------------------------------------------------
" Numbers: floats first, then long/hex/binary/decimal integers
" ---------------------------------------------------------------------------
syn match   larkinFloat   /\<[0-9][0-9_]*\.[0-9][0-9_]*\%([eE][+-]\=[0-9][0-9_]*\)\=\>/
syn match   larkinNumber  /\<0[xX][0-9a-fA-F_]\+\%(L\)\?\>/
syn match   larkinNumber  /\<0[bB][01_]\+\%(L\)\?\>/
syn match   larkinNumber  /\<[0-9][0-9_]*\%(L\)\?\>/

" ---------------------------------------------------------------------------
" Keywords (v0.1 + v0.2 + v0.2.2 + v0.2.3 + v0.2.4)
" ---------------------------------------------------------------------------
syn keyword larkinKeyword fn let mut if else while for in return break continue loop struct enum impl trait match import export as from true false nil lazy try except finally raise with class newtype type super believe and or not do until guard defer is team together share move async await const static switch case default where pre post contract_assert

" v0.2.3 keyword groups: defined after larkinKeyword so they win at the same
" start position.  `and`/`or`/`not` are logical operators, `is` is the runtime
" type-test operator (used by `is`, `is not` and `not is`), `do`/`until` are
" loop keywords, and `guard`/`defer` are statement keywords.
syn keyword larkinLogical   and or not
syn keyword larkinTypeTest  is
syn keyword larkinRepeat    do until
syn keyword larkinGuard     guard
syn keyword larkinDefer     defer

" v0.2.4 pre-release keyword groups: `team` declares a static function
" namespace, `together` introduces a tuple-collection expression and `share`
" contributes one value to it.  `share` is a reserved keyword (not an identifier).
syn keyword larkinTeam      team
syn keyword larkinTogether  together
syn keyword larkinShare     share

" 0.2.4 ownership keyword: `move` transfers ownership of a local binding.
syn keyword larkinMove      move
" 0.2.5-Snapshot2: `async` / `await` task expressions.
syn keyword larkinAsync     async await
" 0.2.5-PreRelease1: storage kinds, C-style switch and trait bounds.
syn keyword larkinStorage    const static
syn keyword larkinSwitch     switch case default
syn keyword larkinWhere      where
" 0.2.5-PreRelease2: declarative contracts and assertion clause.
syn keyword larkinContract   pre post contract_assert
" 0.3.1-Snapshot1-Phase5: C ABI declaration keyword.
syn keyword larkinExtern     extern

" ---------------------------------------------------------------------------
" Types and error kinds
" ---------------------------------------------------------------------------
syn keyword larkinTypeKeyword Int Float Bool Char Str Void Any Long Error
syn match   larkinType        /\<[A-Z][A-Za-z0-9_]*\>/
syn keyword larkinErrorType   CustomError Error
syn match   larkinErrorKind   /\<[EWR]\>/

" ---------------------------------------------------------------------------
" Builtins and standard-library modules
" ---------------------------------------------------------------------------
syn keyword larkinBuiltin print println eprintln input panic assert str int float cfg len push open read_file write_file append_file read_line mem_alloc mem_free mem_read mem_write mem_len
syn match   larkinModule  /\<std::[a-z_][A-Za-z0-9_]*/

" ---------------------------------------------------------------------------
" Functions and operators
" ---------------------------------------------------------------------------
syn match   larkinFunction      /\<fn\s\+\zs[A-Za-z_][A-Za-z0-9_]*/
syn match   larkinFunctionCall  /\<[A-Za-z_][A-Za-z0-9_]*\ze\s*(/

syn match   larkinOperator  /\%(\.\.\.\|==\|!=\|<=\|>=\|&&\|||\|<<\|>>\|+=\|-=\|\*=\|\/=\|%=\|->\|=>\|::\|\.\.\)/
syn match   larkinOperator  /[+\-*%=<>!&|^~?:.]/
" v0.2.3 safe cast `expr as? Type`.  `[?]` is an explicit literal `?` so the
" pattern matches `as?` only and never plain `as`.
syn match   larkinCast      /\<as[?]/

" 0.2.4 formal-release syntax.  These are defined after the generic operator
" rules so they win at the same start position (Vim uses the last match).
" Anonymous functions: `fn(x: Int) -> Int { ... }` in expression position.
syn match   larkinLambda    /\<fn\ze\s*(/
" Explicit generic function values: `id::<Int>` / `id::<Int, Str>`.
syn match   larkinTurbofish /::<[^>]*>/ contains=larkinTypeKeyword,larkinType,larkinNumber
" Mutable borrow operator `&mut x` (the shared `&x` stays a plain operator).
syn match   larkinBorrow    /&mut\>/

" ---------------------------------------------------------------------------
" Highlight links
" ---------------------------------------------------------------------------
hi def link larkinKeyword      Keyword
hi def link larkinTypeKeyword  Type
hi def link larkinType         Type
hi def link larkinErrorType    Exception
hi def link larkinErrorKind    Exception
hi def link larkinBuiltin      Function
hi def link larkinFunction     Function
hi def link larkinFunctionCall Function
hi def link larkinModule       Include
hi def link larkinString       String
hi def link larkinChar         Character
hi def link larkinEscape       SpecialChar
hi def link larkinNumber       Number
hi def link larkinFloat        Float
hi def link larkinLineComment  Comment
hi def link larkinBlockComment Comment
hi def link larkinSlashComment Comment
hi def link larkinDocComment   SpecialComment
hi def link larkinShebang      Comment
hi def link larkinDirective    PreProc
hi def link larkinAttribute    PreProc
hi def link larkinOperator     Operator
hi def link larkinLogical      Operator
hi def link larkinTypeTest     Operator
hi def link larkinRepeat       Repeat
hi def link larkinGuard        Conditional
hi def link larkinDefer        Statement
hi def link larkinTeam         Structure
hi def link larkinTogether     Keyword
hi def link larkinShare        Statement
hi def link larkinCast         Operator
hi def link larkinMove        Statement
hi def link larkinAsync       Statement
hi def link larkinLambda      Keyword
hi def link larkinTurbofish   Operator
hi def link larkinBorrow      Operator
hi def link larkinStorage    StorageClass
hi def link larkinSwitch     Conditional
hi def link larkinWhere      Keyword
hi def link larkinInterpolation String
hi def link larkinInterpolationExpr PreProc

let b:current_syntax = "larkin"
