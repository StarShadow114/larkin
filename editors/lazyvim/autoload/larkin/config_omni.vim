" Keyword fallback completion for the Larkin config DSL (.lkc / .lkconfig /
" .config.lks).  Used by ftplugin/larkinconfig.vim via
" `setlocal omnifunc=larkinconfig#omni#complete` when no LSP client is active.

let s:keys = [
      \ 'name', 'version', 'authors', 'description', 'lang', 'entry', 'output',
      \ 'dependencies', 'packages', 'lmm', 'compiler', 'incremental', 'nestle',
      \ 'format', 'test', 'task', 'extra_source_roots',
      \ 'optimization', 'debug_info', 'warnings_as_errors', 'target',
      \ 'enabled', 'cache_dir', 'lock_timeout_ms', 'indent', 'max_width',
      \ 'trailing_comma', 'dir', 'pattern', 'registry', 'venv', 'timeout',
      \ 'encrypt', 'strip_debug', 'mangle', 'junk', 'junk_count',
      \ 'command', 'path', 'git', 'tag',
      \ 'config', 'true', 'false', 'nil',
      \ ]

function! s:collect_words() abort
  let words = {}
  for word in s:keys
    let words[word] = 1
  endfor
  for line in getline(1, '$')
    let index = 0
    while 1
      let match = matchstrpos(line, '[A-Za-z_][A-Za-z0-9_-]*', index)
      if match[1] < 0
        break
      endif
      let words[match[0]] = 1
      let index = match[2]
    endwhile
  endfor
  return words
endfunction

function! larkinconfig#omni#complete(findstart, base) abort
  if a:findstart
    let line = getline('.')
    let column = col('.') - 1
    let start = column
    while start > 0 && line[start - 1] =~# '[A-Za-z0-9_.-]'
      let start -= 1
    endwhile
    return start
  endif
  let matches = []
  for word in sort(keys(s:collect_words()))
    if a:base ==# '' || stridx(word, a:base) == 0
      call add(matches, {'word': word, 'menu': '[larkin config]', 'icase': 0})
    endif
  endfor
  return matches
endfunction
