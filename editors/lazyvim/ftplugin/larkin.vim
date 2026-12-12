" Filetype settings for Larkin (.lk).
"
" The comment syntax is `# ...`; suffixadd lets `gf`/`include`-style jumps and
" `:find` resolve `.lk` files when the extension is omitted.

if exists("b:did_ftplugin")
  finish
endif
let b:did_ftplugin = 1

setlocal commentstring=#\ %s
setlocal suffixesadd=.lk
setlocal iskeyword+=_
setlocal shiftwidth=4
setlocal softtabstop=4
setlocal expandtab

" Keyword fallback completion (buffer words + builtins); the LSP server is the
" primary completion source, this works even when `larkin` is not on PATH.
" `runtime` is a no-op when the autoload file was not installed, so this never
" raises E117.
runtime autoload/larkin/omni.vim
if exists("*larkin#omni#complete")
  setlocal omnifunc=larkin#omni#complete
endif

let b:undo_ftplugin = "setlocal commentstring< suffixesadd< iskeyword< shiftwidth< softtabstop< expandtab< omnifunc<"
