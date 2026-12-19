" Simple keyword completion for Larkin (fallback when no LSP client is active).
"
" Used by ftplugin/larkin.vim via `setlocal omnifunc=larkin#omni#complete`.
" Collects keywords (v0.2.3: and/or/not/do/until/guard/defer/is included; v0.2.4:
" team/together/share/move included; `repeat` is not a keyword), type
" names, builtins and every identifier already
" present in the buffer, then filters by the text before the cursor.

let s:keywords = [
      \ 'and', 'as', 'believe', 'break', 'class', 'continue', 'defer', 'do',
      \ 'else', 'enum', 'except', 'export', 'false', 'finally', 'fn', 'for',
      \ 'from', 'guard', 'if', 'impl', 'import', 'in', 'is', 'lazy', 'let',
      \ 'loop', 'match', 'move', 'mut', 'newtype', 'nil', 'not', 'or', 'raise',
      \ 'return', 'share', 'struct', 'super', 'team', 'together', 'trait',
      \ 'true', 'try', 'type', 'until', 'while', 'with',
      \ 'async', 'await',
      \ ]

let s:types = [
      \ 'Any', 'Bool', 'Byte', 'Char', 'Error', 'Float', 'Int', 'Long',
      \ 'Ptr', 'Range', 'Str', 'Void',
      \ ]

let s:builtins = [
      \ 'append_file', 'assert', 'cfg', 'eprintln', 'float', 'input', 'int', 'len',
      \ 'mem_alloc', 'mem_free', 'mem_len', 'mem_read', 'mem_write', 'open',
      \ 'panic', 'print', 'println', 'push', 'read_file', 'read_line', 'str',
      \ 'write_file', 'CustomError',
      \ ]

let s:modules = [
      \ 'std::io', 'std::os', 'std::sys', 'std::json', 'std::base64',
      \ 'std::ast', 'std::network', 'std::crawler', 'std::py', 'std::time',
      \ 'std::random', 'std::path', 'std::hash', 'std::isyu', 'std::thread',
      \ 'std::yml', 'std::future', 'std::sched',
      \ ]

function! s:collect_words() abort
  let words = {}
  for word in s:keywords + s:types + s:builtins + s:modules
    let words[word] = 1
  endfor
  " Identifiers from the current buffer (all lines; cheap for normal files).
  for line in getline(1, '$')
    let index = 0
    while 1
      let match = matchstrpos(line, '[A-Za-z_][A-Za-z0-9_]*', index)
      if match[1] < 0
        break
      endif
      let words[match[0]] = 1
      let index = match[2]
    endwhile
  endfor
  return words
endfunction

function! larkin#omni#complete(findstart, base) abort
  if a:findstart
    let line = getline('.')
    let column = col('.') - 1
    let start = column
    while start > 0 && line[start - 1] =~# '[A-Za-z0-9_]'
      let start -= 1
    endwhile
    return start
  endif

  let base = a:base
  let matches = []
  for word in sort(keys(s:collect_words()))
    if base ==# '' || stridx(word, base) == 0
      call add(matches, {'word': word, 'menu': '[larkin]', 'icase': 0})
    endif
  endfor
  return matches
endfunction
