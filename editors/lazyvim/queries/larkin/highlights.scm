;; Tree-sitter highlight queries for Larkin (.lk).
;;
;; Optional: this file only has an effect for users that install a
;; nvim-treesitter grammar named `larkin` (the LSP server and the Vim syntax
;; file work without Tree-sitter).  The node names below describe the grammar
;; we expect; unknown captures are ignored by nvim-treesitter, so this file is
;; safe to ship even when no grammar is installed.
;;
;; Install instructions: see editors/lazyvim/README.md.

; ---------------------------------------------------------------------------
; Comments
; ---------------------------------------------------------------------------
(comment) @comment
(line_comment) @comment
(block_comment) @comment
(doc_comment) @comment.documentation

; ---------------------------------------------------------------------------
; Literals
; ---------------------------------------------------------------------------
(string_literal) @string
(char_literal) @character
(integer_literal) @number
(long_literal) @number
(float_literal) @number.float
(boolean_literal) @boolean

; ---------------------------------------------------------------------------
; Keywords
; ---------------------------------------------------------------------------
[
  "fn" "let" "mut" "if" "else" "while" "for" "in" "return" "break"
  "continue" "loop" "struct" "enum" "impl" "trait" "match" "import"
  "export" "as" "from" "true" "false" "nil" "lazy" "try" "except"
  "finally" "raise" "with" "class" "newtype" "type" "super" "believe"
  "and" "or" "not" "do" "until" "guard" "defer" "is"
  "team" "together" "share" "move" "async" "await"
  "const" "static" "switch" "case" "default" "where"
  "pre" "post" "contract_assert" "extern"
] @keyword

; ---------------------------------------------------------------------------
; Types
; ---------------------------------------------------------------------------
(type_identifier) @type
(primitive_type) @type.builtin
[
  "Int" "Float" "Bool" "Char" "Str" "Void" "Any" "Long" "Error"
] @type.builtin

; ---------------------------------------------------------------------------
; Attributes, directives, shebang
; ---------------------------------------------------------------------------
(attribute) @attribute
(inner_attribute) @attribute
(directive) @preproc
(shebang) @comment

; 0.2.4 formal-release syntax.  Node names describe the grammar we expect;
; unknown nodes are ignored by nvim-treesitter, so these entries are inert until
; a matching `larkin` grammar is installed.
(lambda_expression "fn" @keyword)
(closure_expression "fn" @keyword)
(function_type "fn" @keyword)
(capture_list (identifier) @variable)
(lambda_parameters (identifier) @variable.parameter)
(move_expression "move" @keyword)
(async_expression "async" @keyword)
(await_expression "await" @keyword)
(borrow_expression operator: _ @operator)
(turbofish "::" @operator "<" @punctuation.bracket ">" @punctuation.bracket)
(type_arguments (type_identifier) @type)
(generic_function_value name: (identifier) @function)

; ---------------------------------------------------------------------------
; Functions and calls
; ---------------------------------------------------------------------------
(function_declaration name: (identifier) @function)
(function_signature name: (identifier) @function)
(call_expression function: (identifier) @function.call)
(method_call name: (identifier) @function.method)
(method_declaration name: (identifier) @function.method)

; ---------------------------------------------------------------------------
; Modules and members
; ---------------------------------------------------------------------------
(module_path) @module
(path_expression) @module
(field_expression field: (identifier) @property)
(struct_declaration name: (identifier) @type)
(enum_declaration name: (identifier) @type)
(trait_declaration name: (identifier) @type)
(class_declaration name: (identifier) @type)
(enum_variant name: (identifier) @constant)
(field_declaration name: (identifier) @property)

; ---------------------------------------------------------------------------
; Errors and operators
; ---------------------------------------------------------------------------
(error_kind) @constant.builtin
(error_type) @type.builtin
(error_value) @type.builtin
(binary_expression operator: _ @operator)
(unary_expression operator: _ @operator)
(assignment_expression operator: _ @operator)
(range_expression operator: _ @operator)

; ---------------------------------------------------------------------------
; Punctuation
; ---------------------------------------------------------------------------
["(" ")" "[" "]" "{" "}"] @punctuation.bracket
["," ";" ":" "::" "."] @punctuation.delimiter

; 0.2.5-PreRelease1 syntax (inert until a matching grammar is installed).
(interpolated_string) @string
(interpolation "{" @punctuation.bracket "}" @punctuation.bracket)
(switch_expression "switch" @keyword "case" @keyword "default" @keyword)
(storage_declaration "const" @keyword "static" @keyword)
(where_clause "where" @keyword)
(type_bound (type_identifier) @type)
(typed_empty_array (type_identifier) @type)
; 0.2.5-PreRelease2 contracts (inert until a matching grammar is installed).
(contract_assert_expression "contract_assert" @keyword)
(pre_clause "pre" @keyword)
(post_clause "post" @keyword)
