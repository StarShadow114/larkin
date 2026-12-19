" Filetype detection for the Larkin config DSL (0.2.5-Snapshot1).
"
" `.lkc` / `.lkconfig` are Larkin config files; `.config.lks` is the
" project-root config script.  All three share the `larkinconfig` filetype,
" syntax file and LSP support.
augroup larkin_config_ftdetect
  autocmd!
  autocmd BufRead,BufNewFile *.lkc,*.lkconfig setfiletype larkinconfig
  autocmd BufRead,BufNewFile .config.lks setfiletype larkinconfig
augroup END
