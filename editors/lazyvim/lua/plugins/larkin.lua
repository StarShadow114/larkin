-- Larkin language support for LazyVim (v0.2.5-PreRelease1).
--
-- Copy this file to ~/.config/nvim/lua/plugins/larkin.lua (see
-- editors/lazyvim/README.md).  It registers the `larkin` server with
-- nvim-lspconfig and extends LazyVim's default nvim-cmp capabilities.
--
-- The server executable is `larkin lsp`; install `bin/larkin` on PATH first.
return {
  {
    "neovim/nvim-lspconfig",
    init = function()
      -- `.lk`/`.lks` are Larkin source; `.vas` is VirtualASM assembly; `.lkc`/
      -- `.lkconfig` and `.config.lks` are the 0.2.5 config DSL.  The language
      -- server handles all three (`.vas` gets assembler diagnostics and
      -- completion, config files get DSL diagnostics/completion, neither is
      -- handed to the Larkin parser).  `.lko` is a compiled bytecode artifact.
      vim.filetype.add({
        extension = {
          lk = "larkin", lks = "larkin", vas = "vas",
          lkc = "larkinconfig", lkconfig = "larkinconfig",
        },
        filename = { [".config.lks"] = "larkinconfig" },
      })
    end,
    opts = function(_, opts)
      -- Low-memory / Termux mode.  Set `vim.g.larkin_lsp` before the plugin
      -- loads: "auto" (default), "full", "light" or "off".
      --   light: diagnostics only on save; directory scanning of project and
      --          stdlib modules stays enabled (no temporary project copy)
      --   off:   no language server at all (syntax/ftplugin still work)
      local requested = vim.g.larkin_lsp or "auto"
      if requested == "off" then
        return opts
      end
      local is_termux = (vim.env.TERMUX_VERSION ~= nil)
        or ((vim.env.PREFIX or ""):find("com.termux", 1, true) ~= nil)
      local light = requested == "light" or (requested == "auto" and is_termux)

      -- Merge nvim-cmp's LSP capabilities into the client capabilities that
      -- LazyVim passes to every server.  No hard dependency: if nvim-cmp is
      -- not installed we fall back to Neovim's built-in defaults.
      local capabilities = opts.capabilities or {}
      local ok, cmp_lsp = pcall(require, "cmp_nvim_lsp")
      if ok and type(cmp_lsp.default_capabilities) == "function" then
        capabilities = vim.tbl_deep_extend("force", capabilities, cmp_lsp.default_capabilities())
      elseif type(vim.lsp.protocol.make_client_capabilities) == "function" then
        capabilities = vim.tbl_deep_extend("force", capabilities, vim.lsp.protocol.make_client_capabilities())
      end
      opts.capabilities = capabilities

      opts.servers = opts.servers or {}
      opts.servers.larkin = vim.tbl_deep_extend("force", opts.servers.larkin or {}, {
        cmd = { "larkin", "lsp" },
        filetypes = { "larkin", "vas", "larkinconfig" },
        -- A Larkin project is rooted at the nearest project.yml; `.git`
        -- keeps the server attached to a checkout that has no project file.
        root_markers = { "project.yml", ".git" },
        settings = {
          larkin = {
            -- "en" or "zh"; `larkin lsp` falls back to project.yml's `lang`.
            lang = "en",
            -- Termux defaults: publish diagnostics on save (not on every
            -- keystroke), but keep project/stdlib scanning enabled so imports
            -- resolve and cross-file diagnostics work.
            light = light,
            diagnostics_on_change = not light,
            project_analysis = true,
            max_project_files = light and 300 or 2000,
            max_project_bytes = light and (4 * 1024 * 1024) or (32 * 1024 * 1024),
          },
        },
        init_options = {
          larkin = {
            light = light,
            diagnostics_on_change = not light,
            project_analysis = true,
          },
        },
      })
      return opts
    end,
  },
}
