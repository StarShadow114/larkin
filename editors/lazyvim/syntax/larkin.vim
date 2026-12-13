" Vim syntax file for the Larkin programming language.
"
" Language:   Larkin (.lk)
" Maintainer: Larkin Language Team
" Install:    copy to ~/.config/nvim/syntax/larkin.vim (or use the
"             editors/lazyvim plugin directory on 'runtimepath').
"
" Covers v0.1 + v0.2 + v0.2.2: keywords, type keywords, @attributes, # directives and
" #![inner attributes], shebang lines, strings/chars with escapes, decimal,
" long (123L), hex and binary numbers, comments, operators, functions, user
" types, stdlib modules, builtins, error kinds (E/W/R) and CustomError.

if exists("b:current_syntax")
  finish
endif

syn case match
syn sync fromstart

" ---------------------------------------------------------------------------
" Comments (defined first so the `#` directives below take precedence)
" ---------------------------------------------------------------------------
syn match   larkinLineComment   /#.*$/ contains=@Spell
syn region  larkinBlockComment  start="/\*" end="\*/" contains=@Spell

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

" ---------------------------------------------------------------------------
" Numbers: floats first, then long/hex/binary/decimal integers
" ---------------------------------------------------------------------------
syn match   larkinFloat   /\<[0-9][0-9_]*\.[0-9][0-9_]*\%([eE][+-]\=[0-9][0-9_]*\)\=\>/
syn match   larkinNumber  /\<0[xX][0-9a-fA-F_]\+\%(L\)\?\>/
syn match   larkinNumber  /\<0[bB][01_]\+\%(L\)\?\>/
syn match   larkinNumber  /\<[0-9][0-9_]*\%(L\)\?\>/

" ---------------------------------------------------------------------------
" Keywords (v0.1 + v0.2)
" ---------------------------------------------------------------------------
syn keyword larkinKeyword fn let mut if else while for in return break continue loop struct enum impl trait match import export as from true false nil lazy try except finally raise with class newtype type super believe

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
hi def link larkinShebang      Comment
hi def link larkinDirective    PreProc
hi def link larkinAttribute    PreProc
hi def link larkinOperator     Operator

let b:current_syntax = "larkin"
