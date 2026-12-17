" Vim syntax file for VirtualASM assembly (.vas) — Larkin 0.2.4.
"
" VirtualASM is the embedded virtual assembly language of Larkin (see
" docs/en/vas/).  One instruction per line; `;` or `#` start a comment; labels
" are `name:` at the start of a line (possibly several, or before an
" instruction); mnemonics and registers are case-insensitive while labels are
" case-sensitive; operands are registers (r0..r15), labels and immediates
" (decimal or 0x hex, optionally signed).
"
" Groups: vasComment, vasLabelDef, vasLabelRef, vasMnemonic (all 39
" instructions incl. HLT), vasRegister, vasNumber, vasHex, vasBracket,
" vasComma.  This file is self-contained and works without any LSP client.

if exists("b:current_syntax")
  finish
endif

syn case ignore

" Comments: ';' and '#' both run to the end of the line.  Defined before the
" other groups so a comment starting earlier on the line consumes keywords.
syn match   vasComment     /[;#].*$/

" Generic identifiers, i.e. label references in JMP/JZ/.../CALL operands.
" Defined before mnemonics, registers and label definitions so those more
" specific groups win at the same start position.
syn match   vasLabelRef    /\<[A-Za-z_][A-Za-z0-9_]*\>/

" Instruction mnemonics (case-insensitive in VirtualASM).
syn keyword vasMnemonic MOVI MOV ADD SUB MUL DIV MOD AND OR XOR NEG NOT CMP JMP JZ JEQ JNZ JGT JLT LOAD STORE PUSH POP CALL RET SET_SP GET_SP SET_PC GET_PC PRIV_ON PRIV_OFF CALL_LK INT IRET EI DI HALT HLT NOP

" Registers: r0..r15 by default, plus any higher rN written in the buffer.
syn match   vasRegister    /\<[rR][0-9]\+\>/

" Immediates: decimal (optionally signed) and 0x/0X hex.
syn match   vasNumber      /-\?\<[0-9]\+\>/
syn match   vasHex         /-\?0[xX][0-9a-fA-F]\+/

" Operand punctuation.
syn match   vasBracket     /[\[\]]/
syn match   vasComma       /,/

" Label definitions at the start of a line: one or more `name:` prefixes
" before the instruction.  Defined last so a label named like a mnemonic
" (e.g. `halt:`) is still highlighted as a label definition.
syn match   vasLabelDef    /^\%(\s*[A-Za-z_][A-Za-z0-9_]*\s*:\)\+/

hi def link vasComment     Comment
hi def link vasLabelDef    Label
hi def link vasLabelRef    Identifier
hi def link vasMnemonic    Keyword
hi def link vasRegister    Identifier
hi def link vasNumber      Number
hi def link vasHex         Number
hi def link vasBracket     Delimiter
hi def link vasComma       Delimiter

let b:current_syntax = "vas"
