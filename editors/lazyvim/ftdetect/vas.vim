" Filetype detection for VirtualASM (`.vas`) assembly sources (Larkin 0.2.4).
"
" `setfiletype` leaves an already-detected filetype untouched, so a modeline or
" another plugin can still override the default.
augroup larkin_vas_ftdetect
  autocmd!
  autocmd BufRead,BufNewFile *.vas setfiletype vas
augroup END
