" Filetype settings for the Larkin config DSL (.lkc / .lkconfig / .config.lks).

if exists("b:did_ftplugin")
  finish
endif
let b:did_ftplugin = 1

setlocal commentstring=#\ %s
setlocal iskeyword+=_,-,.
setlocal shiftwidth=4
setlocal softtabstop=4
setlocal expandtab

" Fallback completion for config keys when no LSP client is attached.
runtime autoload/larkin/config_omni.vim
if exists("*larkinconfig#omni#complete")
  setlocal omnifunc=larkinconfig#omni#complete
endif

let b:undo_ftplugin = "setlocal commentstring< iskeyword< shiftwidth< softtabstop< expandtab< omnifunc<"
