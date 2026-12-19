" Vim syntax file for the Larkin config DSL (.lkc / .lkconfig / .config.lks).
"
" 0.2.5-Snapshot2.  The same declarative DSL is used by all three spellings;
" `larkin config` parses it into the project.yml-shaped dictionary consumed by
" the normal configuration validator.
"
" Groups: lkcComment, lkcKeyword (config/task), lkcSection, lkcKey, lkcTask,
" lkcString, lkcNumber, lkcBoolean, lkcOperator, lkcBracket, lkcSeparator.

if exists("b:current_syntax")
  finish
endif

syn case match
syn sync fromstart

" Comments: #, // and /* */ (strings are defined later and win inside quotes).
syn match   lkcComment  /#.*$/ contains=@Spell
syn match   lkcComment  /\/\/.*$/ contains=@Spell
syn region  lkcComment  start="/\*" end="\*/" contains=@Spell

syn keyword lkcKeyword  config task
syn keyword lkcBoolean  true false nil null

" Section blocks: `compiler { ... }`, `task { ... }` and named tasks.
syn match   lkcSection  /\<[A-Za-z_][A-Za-z0-9_]*\ze\s*{/
syn match   lkcTask     /\<task\s\+\zs[A-Za-z_][A-Za-z0-9_-]*/

" Keys on the left of `=` or `:`.  Defined after sections so a key inside a
" block and a section name can use different groups.
syn match   lkcKey      /\<[A-Za-z_][A-Za-z0-9_.-]*\ze\s*[=:]/

syn region  lkcString   start=/"/ skip=/\\./ end=/"/
syn region  lkcString   start=/'/ skip=/\\./ end=/'/
syn match   lkcNumber   /\<0[xX][0-9a-fA-F_]\+\>/
syn match   lkcNumber   /\<0[bB][01_]\+\>/
syn match   lkcNumber   /\<[-+]\=[0-9][0-9_]*\%(\.[0-9][0-9_]*\)\=\%([eE][+-]\=[0-9]\+\)\=\>/

syn match   lkcOperator /[=:]/
syn match   lkcBracket  /[{}\[\]]/
syn match   lkcSeparator /[;,]/

hi def link lkcComment   Comment
hi def link lkcKeyword   Keyword
hi def link lkcSection   Structure
hi def link lkcTask      Function
hi def link lkcKey       Identifier
hi def link lkcString    String
hi def link lkcNumber    Number
hi def link lkcBoolean   Boolean
hi def link lkcOperator  Operator
hi def link lkcBracket   Delimiter
hi def link lkcSeparator Delimiter

let b:current_syntax = "larkinconfig"
