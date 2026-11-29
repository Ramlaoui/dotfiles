local tectonic_fallback = false

return {
  {
    "lervag/vimtex",
    -- VimTeX releases after 2.18 require Neovim 0.12.4.
    tag = vim.fn.has("nvim-0.12.4") == 0 and "v2.18" or nil,
    tag = "v2.18",
    ft = { "tex", "plaintex", "context" },
    init = function()
      if vim.fn.executable("latexmk") == 0 and vim.fn.executable("tectonic") == 1 then
        tectonic_fallback = true
        vim.g.vimtex_compiler_method = "tectonic"
      end
      vim.g.vimtex_view_method = "sioyek"
      vim.g.vimtex_quickfix_mode = 0
      vim.g.tex_flavor = "latex"
      vim.g.vimtex_mappings_enabled = 1
      vim.g.vimtex_context_pdf_viewer = "sioyek"
      local bridge = vim.fn.expand("~/.config/tmux/plugins/tmux-opener/integration/vimtex.lua")
      if vim.fn.filereadable(bridge) == 1 then
        dofile(bridge).setup()
      end
    end,
    config = function()
      local reviews_running = {}

      local function overleaf_review()
        local bufnr = vim.api.nvim_get_current_buf()
        local state = vim.b[bufnr].vimtex
        if type(state) ~= "table" or not state.tex or not state.compiler then
          vim.notify("Open a LaTeX document with VimTeX first", vim.log.levels.ERROR)
          return
        end
        local project_config = vim.fs.find(".olcli.json", {
          path = state.root, upward = true, type = "file",
        })[1]
        local project_root = project_config and vim.fs.dirname(project_config) or state.root
        if reviews_running[state.tex] then
          vim.notify("An Overleaf review is already running for this document", vim.log.levels.WARN)
          return
        end
        -- olcli reads disk, so require saved project buffers without saving them implicitly.
        for _, buffer in ipairs(vim.api.nvim_list_bufs()) do
          local name = vim.api.nvim_buf_get_name(buffer)
          if vim.bo[buffer].modified and vim.startswith(name, project_root .. "/") then
            vim.notify("Save your project buffers before running :OverleafReview", vim.log.levels.WARN)
            return
          end
        end
        local compiler = state.compiler
        if compiler.name ~= "tectonic" and compiler.name ~= "latexmk" then
          vim.notify("OverleafReview supports VimTeX's tectonic and latexmk compilers", vim.log.levels.ERROR)
          return
        end
        local compile = type(compiler.executable) == "table" and vim.deepcopy(compiler.executable)
          or { compiler.executable or compiler.name }
        for _, executable in ipairs({ "olcli", "latexdiff", compile[1] }) do
          if vim.fn.executable(executable) == 0 then
            vim.notify("OverleafReview requires " .. executable .. " on PATH", vim.log.levels.ERROR)
            return
          end
        end

        local directory = vim.fs.joinpath(project_root, ".olcli-diff")
        local stem = vim.fn.fnamemodify(state.tex, ":t:r") .. "-diff"
        local tex = vim.fs.joinpath(directory, stem .. ".tex")
        local pdf = vim.fs.joinpath(directory, stem .. ".pdf")
        local staging = vim.fs.joinpath(directory, ".build-" .. stem)
        vim.fn.mkdir(staging, "p")
        vim.list_extend(compile, compiler.options)
        -- Overleaf compiles past recoverable errors, so the review must too.
        if compiler.name == "tectonic" then
          vim.list_extend(compile, {
            "-Z", "search-path=" .. state.root, "-Z", "continue-on-errors", "--outdir", staging,
          })
        else
          local engine = vim.fn.eval("b:vimtex.compiler.get_engine()")
          vim.list_extend(compile, vim.split(engine, "%s+", { trimempty = true }))
          vim.list_extend(compile, { "-f", "-interaction=nonstopmode", "-outdir=" .. staging })
        end
        table.insert(compile, tex)

        reviews_running[state.tex] = true
        local function fail(message)
          reviews_running[state.tex] = nil
          vim.notify("OverleafReview: " .. message, vim.log.levels.ERROR)
        end
        local function run(argv, cwd, done)
          -- Continuing past errors can make TeX loop forever, so never wait indefinitely.
          local ok, err = pcall(vim.system, argv, { cwd = cwd, text = true, timeout = 300000 }, function(result)
            vim.schedule(function()
              if result.code == 124 then
                fail(argv[1] .. " timed out after 5 minutes")
                return
              end
              if result.code ~= 0 then
                local detail = ((result.stderr or "") .. (result.stdout or "")):sub(-3000)
                fail(argv[1] .. " failed (" .. result.code .. ")\n" .. detail)
                return
              end
              local success, error_message = pcall(done, result)
              if not success then
                fail(tostring(error_message))
              end
            end)
          end)
          if not ok then
            fail(tostring(err))
          end
        end

        vim.notify("Generating Overleaf review…")
        run({
          "olcli", "diff", "--latexdiff",
          "--main", vim.fs.relpath(project_root, state.tex),
          "--output", tex,
          -- Flattening may inline only the local .bbl; don't mark up bibliography boilerplate.
          -- Markup inside edited tabulars breaks alignment, so show tables in their new form.
          "--latexdiff-opt=--add-to-config=PICTUREENV=thebibliography;tabular",
        }, project_root, function()
          run(compile, state.root, function(result)
            local ok, err = vim.uv.fs_rename(vim.fs.joinpath(staging, stem .. ".pdf"), pdf)
            if not ok then
              fail("Could not publish the review PDF: " .. tostring(err))
              return
            end
            reviews_running[state.tex] = nil
            local output = (result.stderr or "") .. (result.stdout or "")
            local errors, seen = {}, {}
            for line in output:gmatch("[^\n]+") do
              if (line:match("^error:") or line:match("^!")) and not seen[line] then
                seen[line] = true
                table.insert(errors, line)
              end
            end
            if #errors > 0 then
              vim.notify("Overleaf review ready with LaTeX errors (Overleaf ignores these too):\n"
                .. table.concat(errors, "\n"), vim.log.levels.WARN)
            else
              vim.notify("Overleaf review ready: " .. pdf)
            end
            if vim.api.nvim_buf_is_valid(bufnr) then
              vim.api.nvim_buf_call(bufnr, function()
                vim.fn["vimtex#view#view"](pdf)
              end)
            end
          end)
        end)
      end

      local function register_review(bufnr)
        vim.api.nvim_buf_create_user_command(bufnr, "OverleafReview", overleaf_review, {
          desc = "Compare Overleaf with saved local files and view a local review PDF",
        })
        for _, lhs in ipairs({ "<localleader>lr", "<localleader>ld" }) do
          vim.keymap.set("n", lhs, "<cmd>OverleafReview<cr>", {
            buffer = bufnr, silent = true, desc = "Review local changes against Overleaf",
          })
        end
      end
      if vim.tbl_contains({ "tex", "plaintex", "context" }, vim.bo.filetype) then
        register_review(vim.api.nvim_get_current_buf())
      end

      if tectonic_fallback then
        local waiting_for_compiler = {}
        local group = vim.api.nvim_create_augroup("vimtex_tectonic_compile_on_save", { clear = true })

        local function compile_when_idle(bufnr)
          if not waiting_for_compiler[bufnr] then
            return
          end
          if not vim.api.nvim_buf_is_valid(bufnr) then
            waiting_for_compiler[bufnr] = nil
            return
          end
          local state = vim.b[bufnr].vimtex
          local running = false
          if type(state) == "table" and type(state.compiler) == "table" then
            local ok, value = pcall(vim.api.nvim_buf_call, bufnr, function()
              return vim.fn.eval("b:vimtex.compiler.is_running()")
            end)
            running = ok and (value == 1 or value == true)
          end
          if running then
            vim.defer_fn(function()
              compile_when_idle(bufnr)
            end, 100)
            return
          end
          waiting_for_compiler[bufnr] = nil
          vim.api.nvim_buf_call(bufnr, function()
            vim.cmd("VimtexCompileSS")
          end)
        end

        vim.api.nvim_create_autocmd("BufWritePost", {
          group = group,
          pattern = { "*.tex", "*.latex" },
          callback = function(args)
            if type(vim.b[args.buf].vimtex) ~= "table" then
              return
            end
            if waiting_for_compiler[args.buf] then
              return
            end
            waiting_for_compiler[args.buf] = true
            compile_when_idle(args.buf)
          end,
        })
      end

      local default_compiler_options = {
        "-verbose",
        "-file-line-error",
        "-synctex=1",
        "-interaction=nonstopmode",
        "-shell-escape",
      }
      local lualatex_compiler_options = {
        "-verbose",
        "-pdflatex=lualatex",
        "-file-line-error",
        "-synctex=1",
        "-interaction=nonstopmode",
        "-shell-escape",
      }

      local function figures_dir(bufnr)
        local vimtex = vim.b[bufnr].vimtex
        if type(vimtex) ~= "table" or type(vimtex.root) ~= "string" or vimtex.root == "" then
          vim.notify("VimTeX project root is unavailable", vim.log.levels.ERROR)
          return nil
        end
        return vim.fs.joinpath(vimtex.root, "figures")
      end

      local function create_figure(bufnr)
        vim.cmd.stopinsert()
        local directory = figures_dir(bufnr)
        if not directory then
          return
        end
        local output = vim.fn.system({
          "inkscape-figures",
          "create",
          vim.api.nvim_get_current_line(),
          directory,
        })
        if vim.v.shell_error ~= 0 then
          vim.notify(output, vim.log.levels.ERROR)
          return
        end
        vim.cmd.write()
      end

      local function edit_figures(bufnr)
        local directory = figures_dir(bufnr)
        if not directory then
          return
        end
        local job = vim.fn.jobstart({ "inkscape-figures", "edit", directory }, { detach = true })
        if job <= 0 then
          vim.notify("Failed to launch inkscape-figures", vim.log.levels.ERROR)
        end
      end

      vim.api.nvim_create_autocmd("FileType", {
        pattern = { "tex", "plaintex", "context" },
        callback = function(ev)
          local bufnr = ev.buf
          register_review(bufnr)

          vim.keymap.set("n", "<localleader>lcd", function()
            vim.g.vimtex_compiler_latexmk = { options = default_compiler_options }
            vim.cmd("VimtexCompile")
          end, { buffer = bufnr, silent = true, desc = "Vimtex compile (pdflatex)" })

          vim.keymap.set("n", "<localleader>lcl", function()
            vim.g.vimtex_compiler_latexmk = { options = lualatex_compiler_options }
            vim.cmd("VimtexCompile")
          end, { buffer = bufnr, silent = true, desc = "Vimtex compile (lualatex)" })

          if vim.fn.executable("inkscape-figures") == 1 then
            vim.keymap.set("i", "<C-f>", function()
              create_figure(bufnr)
            end, { buffer = bufnr, silent = true, desc = "Inkscape figure create" })

            vim.keymap.set("n", "<C-f>", function()
              edit_figures(bufnr)
            end, { buffer = bufnr, silent = true, desc = "Inkscape figure edit" })
          end
        end,
      })
    end,
  },
}
