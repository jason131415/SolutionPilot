# 第三方组件许可声明（THIRD_PARTY_NOTICES）

本软件 SolutionPilot 采用 **MIT 开源协议**发布（见 [`LICENSE`](LICENSE)）。软件内含下列第三方开源组件，
这些组件由其各自作者授权，**独立适用其原有许可条款**。

## 范围说明

- **交付目标**：Linux / amd64（Docker 镜像）。仅该平台实际分发的组件被列入。
- **后端**：Python 包 80 个，按 `backend/requirements.txt` 安装（含传递依赖）。
- **前端**：npm 包 371 个 —— `package.json` 生产依赖及其传递依赖（`package-lock.json` 中 `dev != true`），
  以及 Next.js standalone 产物中追踪到的运行时依赖。构建期与开发工具链（devDependencies）不随交付物分发，未列入。
- 合计 **451** 个组件。

## 需特别履行的许可义务

| 组件 | 许可 | 义务 |
|---|---|---|
| psycopg / psycopg-binary（PyPI） | LGPL-3.0-only | 以库形式被 Python 动态导入（非静态链接）。需向接收方提供该组件源码或获取途径，并允许其替换该库。 |
| sharp-libvips（npm / @img/*） | LGPL-3.0-or-later | libvips 作为独立共享库被 sharp 调用。需向接收方提供该组件源码或获取途径，并允许其替换。 |
| certifi / pathspec（PyPI） | MPL-2.0 | 文件级 copyleft。未修改其源文件，无需开源本软件；需保留其许可声明。 |
| caniuse-lite（npm） | CC-BY-4.0 | 需署名。本文件即履行署名义务。 |

> 上述 LGPL 组件的源码可从其官方开源仓库获取（PyPI: `psycopg`；npm: `@img/sharp-libvips-*`），
> 也可按组件名在 pypi.org / npmjs.com 检索。

## MIT（350 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `@babel/code-frame` | 7.29.7 | npm |
| `@babel/compat-data` | 7.29.7 | npm |
| `@babel/core` | 7.29.7 | npm |
| `@babel/generator` | 7.29.8 | npm |
| `@babel/helper-annotate-as-pure` | 7.29.7 | npm |
| `@babel/helper-compilation-targets` | 7.29.7 | npm |
| `@babel/helper-create-class-features-plugin` | 7.29.7 | npm |
| `@babel/helper-globals` | 7.29.7 | npm |
| `@babel/helper-member-expression-to-functions` | 7.29.7 | npm |
| `@babel/helper-module-imports` | 7.29.7 | npm |
| `@babel/helper-module-transforms` | 7.29.7 | npm |
| `@babel/helper-optimise-call-expression` | 7.29.7 | npm |
| `@babel/helper-plugin-utils` | 7.29.7 | npm |
| `@babel/helper-replace-supers` | 7.29.7 | npm |
| `@babel/helper-skip-transparent-expression-wrappers` | 7.29.7 | npm |
| `@babel/helper-string-parser` | 7.29.7 | npm |
| `@babel/helper-validator-identifier` | 7.29.7 | npm |
| `@babel/helper-validator-option` | 7.29.7 | npm |
| `@babel/helpers` | 7.29.7 | npm |
| `@babel/parser` | 7.29.8 | npm |
| `@babel/plugin-syntax-jsx` | 7.29.7 | npm |
| `@babel/plugin-syntax-typescript` | 7.29.7 | npm |
| `@babel/plugin-transform-modules-commonjs` | 7.29.7 | npm |
| `@babel/plugin-transform-typescript` | 7.29.7 | npm |
| `@babel/preset-typescript` | 7.29.7 | npm |
| `@babel/runtime` | 7.29.7 | npm |
| `@babel/template` | 7.29.7 | npm |
| `@babel/traverse` | 7.29.8 | npm |
| `@babel/types` | 7.29.8 | npm |
| `@base-ui/react` | 1.8.0 | npm |
| `@base-ui/utils` | 0.4.0 | npm |
| `@emnapi/runtime` | 1.11.3 | npm |
| `@floating-ui/core` | 1.8.0 | npm |
| `@floating-ui/dom` | 1.8.0 | npm |
| `@floating-ui/react-dom` | 2.1.9 | npm |
| `@floating-ui/utils` | 0.2.12 | npm |
| `@hono/node-server` | 2.1.1 | npm |
| `@img/colour` | 1.1.0 | npm |
| `@jridgewell/gen-mapping` | 0.3.13 | npm |
| `@jridgewell/remapping` | 2.3.5 | npm |
| `@jridgewell/resolve-uri` | 3.1.2 | npm |
| `@jridgewell/sourcemap-codec` | 1.6.0 | npm |
| `@jridgewell/trace-mapping` | 0.3.31 | npm |
| `@modelcontextprotocol/sdk` | 1.30.0 | npm |
| `@next/env` | 16.3.4 | npm |
| `@next/swc-linux-arm64-gnu` | 16.3.4 | npm |
| `@next/swc-linux-arm64-musl` | 16.3.4 | npm |
| `@next/swc-linux-x64-gnu` | 16.3.4 | npm |
| `@next/swc-linux-x64-musl` | 16.3.4 | npm |
| `@nodelib/fs.scandir` | 2.1.5 | npm |
| `@nodelib/fs.stat` | 2.0.5 | npm |
| `@nodelib/fs.walk` | 1.2.8 | npm |
| `@sec-ant/readable-stream` | 0.4.1 | npm |
| `@sindresorhus/merge-streams` | 4.0.0 | npm |
| `@ts-morph/common` | 0.27.0 | npm |
| `@types/validate-npm-package-name` | 4.0.2 | npm |
| `accepts` | 2.0.0 | npm |
| `ajv` | 8.20.0 | npm |
| `ajv` | 8.20.0 | npm |
| `ajv` | 8.20.0 | npm |
| `ajv-formats` | 3.0.1 | npm |
| `ajv-formats` | 2.1.1 | npm |
| `alembic` | 1.19.2 | PyPI |
| `annotated-doc` | 0.0.5 | PyPI |
| `annotated-types` | 0.8.0 | PyPI |
| `ansi-colors` | 4.1.3 | npm |
| `ansi-regex` | 5.0.1 | npm |
| `ansi-regex` | 6.3.0 | npm |
| `ansi-regex` | 6.3.0 | npm |
| `anyio` | 4.15.1 | PyPI |
| `ast-types` | 0.16.3 | npm |
| `ast_serialize` | 0.11.1 | PyPI |
| `atomically` | 1.7.0 | npm |
| `balanced-match` | 4.0.4 | npm |
| `body-parser` | 2.3.0 | npm |
| `brace-expansion` | 5.0.9 | npm |
| `braces` | 3.0.3 | npm |
| `browserslist` | 4.28.9 | npm |
| `bundle-name` | 4.1.0 | npm |
| `bytes` | 3.1.2 | npm |
| `call-bind-apply-helpers` | 1.0.2 | npm |
| `call-bound` | 1.0.4 | npm |
| `callsites` | 3.1.0 | npm |
| `chalk` | 5.6.2 | npm |
| `chalk` | 5.6.2 | npm |
| `charset-normalizer` | 3.5.1 | PyPI |
| `cli-cursor` | 5.0.0 | npm |
| `cli-spinners` | 2.9.2 | npm |
| `client-only` | 0.0.1 | npm |
| `clsx` | 2.1.1 | npm |
| `cn` | 0.2.6 | npm |
| `code-block-writer` | 13.0.3 | npm |
| `commander` | 11.1.0 | npm |
| `commander` | 14.0.3 | npm |
| `conf` | 10.2.0 | npm |
| `content-disposition` | 1.1.0 | npm |
| `content-type` | 2.1.0 | npm |
| `content-type` | 1.0.5 | npm |
| `content-type` | 2.1.0 | npm |
| `content-type` | 2.1.0 | npm |
| `convert-source-map` | 2.0.0 | npm |
| `cookie` | 0.7.2 | npm |
| `cookie-signature` | 1.2.2 | npm |
| `cors` | 2.8.6 | npm |
| `cosmiconfig` | 9.0.2 | npm |
| `cross-spawn` | 7.0.6 | npm |
| `cssesc` | 3.0.0 | npm |
| `debounce-fn` | 4.0.0 | npm |
| `debug` | 4.4.3 | npm |
| `dedent` | 1.7.2 | npm |
| `deepmerge` | 4.3.1 | npm |
| `default-browser` | 5.5.1 | npm |
| `default-browser-id` | 5.0.1 | npm |
| `define-lazy-prop` | 2.0.0 | npm |
| `define-lazy-prop` | 3.0.0 | npm |
| `depd` | 2.0.0 | npm |
| `dot-prop` | 6.0.1 | npm |
| `dunder-proto` | 1.0.1 | npm |
| `ee-first` | 1.1.1 | npm |
| `emoji-regex` | 10.6.0 | npm |
| `encodeurl` | 2.0.0 | npm |
| `enquirer` | 2.4.1 | npm |
| `env-paths` | 2.2.1 | npm |
| `error-ex` | 1.3.4 | npm |
| `es-define-property` | 1.0.1 | npm |
| `es-errors` | 1.3.0 | npm |
| `es-object-atoms` | 1.1.2 | npm |
| `escalade` | 3.2.0 | npm |
| `escape-html` | 1.0.3 | npm |
| `etag` | 1.8.1 | npm |
| `eventsource` | 3.0.7 | npm |
| `eventsource-parser` | 3.1.1 | npm |
| `execa` | 5.1.1 | npm |
| `execa` | 9.6.1 | npm |
| `express` | 5.2.1 | npm |
| `express-rate-limit` | 8.7.0 | npm |
| `fast-deep-equal` | 3.1.3 | npm |
| `fast-glob` | 3.3.3 | npm |
| `fast-glob` | 3.3.3 | npm |
| `fastapi` | 0.141.1 | PyPI |
| `fdir` | 6.5.0 | npm |
| `figures` | 6.1.0 | npm |
| `filelock` | 3.32.6 | PyPI |
| `fill-range` | 7.1.1 | npm |
| `finalhandler` | 2.1.1 | npm |
| `find-up` | 3.0.0 | npm |
| `forwarded` | 0.2.0 | npm |
| `fresh` | 2.0.0 | npm |
| `fs-extra` | 11.4.0 | npm |
| `function-bind` | 1.1.2 | npm |
| `fuzzysort` | 3.1.0 | npm |
| `gensync` | 1.0.0-beta.2 | npm |
| `get-east-asian-width` | 1.6.0 | npm |
| `get-intrinsic` | 1.3.0 | npm |
| `get-own-enumerable-keys` | 1.0.0 | npm |
| `get-proto` | 1.0.1 | npm |
| `get-stream` | 6.0.1 | npm |
| `get-stream` | 9.0.1 | npm |
| `gopd` | 1.2.0 | npm |
| `greenlet` | 3.5.5 | PyPI |
| `h11` | 0.16.0 | PyPI |
| `has-symbols` | 1.1.0 | npm |
| `hasown` | 2.0.4 | npm |
| `hono` | 4.13.7 | npm |
| `http-errors` | 2.0.1 | npm |
| `httptools` | 0.8.0 | PyPI |
| `iconv-lite` | 0.7.3 | npm |
| `ignore` | 5.3.2 | npm |
| `import-fresh` | 3.3.1 | npm |
| `iniconfig` | 2.3.0 | PyPI |
| `ip-address` | 10.7.0 | npm |
| `ipaddr.js` | 1.9.1 | npm |
| `is-arrayish` | 0.2.1 | npm |
| `is-docker` | 2.2.1 | npm |
| `is-docker` | 3.0.0 | npm |
| `is-extglob` | 2.1.1 | npm |
| `is-glob` | 4.0.3 | npm |
| `is-in-ssh` | 1.0.0 | npm |
| `is-inside-container` | 1.0.0 | npm |
| `is-interactive` | 2.0.0 | npm |
| `is-number` | 7.0.0 | npm |
| `is-obj` | 2.0.0 | npm |
| `is-obj` | 3.0.0 | npm |
| `is-plain-obj` | 4.1.0 | npm |
| `is-promise` | 4.0.0 | npm |
| `is-regexp` | 3.1.0 | npm |
| `is-stream` | 2.0.1 | npm |
| `is-stream` | 4.0.1 | npm |
| `is-unicode-supported` | 2.1.0 | npm |
| `is-unicode-supported` | 1.3.0 | npm |
| `is-wsl` | 2.2.0 | npm |
| `is-wsl` | 3.1.1 | npm |
| `jose` | 6.2.12 | npm |
| `js-tokens` | 4.0.0 | npm |
| `js-yaml` | 4.3.2 | npm |
| `jsesc` | 3.1.0 | npm |
| `json-parse-even-better-errors` | 2.3.1 | npm |
| `json-schema-traverse` | 1.0.0 | npm |
| `json-schema-traverse` | 1.0.0 | npm |
| `json-schema-traverse` | 1.0.0 | npm |
| `json5` | 2.2.3 | npm |
| `jsonfile` | 6.2.1 | npm |
| `kleur` | 4.1.5 | npm |
| `kleur` | 3.0.3 | npm |
| `librt` | 0.15.0 | PyPI |
| `lines-and-columns` | 1.2.4 | npm |
| `locate-path` | 3.0.0 | npm |
| `log-symbols` | 6.0.0 | npm |
| `Mako` | 1.4.1 | PyPI |
| `markdown-it-py` | 4.2.0 | PyPI |
| `math-intrinsics` | 1.1.0 | npm |
| `media-typer` | 1.1.1 | npm |
| `merge-descriptors` | 2.0.0 | npm |
| `merge-stream` | 2.0.0 | npm |
| `merge2` | 1.4.1 | npm |
| `micromatch` | 4.0.8 | npm |
| `mime-db` | 1.54.0 | npm |
| `mime-types` | 3.0.2 | npm |
| `mimic-fn` | 3.1.0 | npm |
| `mimic-fn` | 2.1.0 | npm |
| `mimic-function` | 5.0.1 | npm |
| `minimist` | 1.2.8 | npm |
| `ms` | 2.1.3 | npm |
| `mypy` | 2.3.1 | PyPI |
| `mypy_extensions` | 1.1.0 | PyPI |
| `nanoid` | 3.3.18 | npm |
| `negotiator` | 1.1.0 | npm |
| `next` | 16.3.4 | npm |
| `next-themes` | 0.4.6 | npm |
| `node-releases` | 2.0.54 | npm |
| `npm-run-path` | 4.0.1 | npm |
| `npm-run-path` | 6.0.0 | npm |
| `object-assign` | 4.1.1 | npm |
| `object-inspect` | 1.13.4 | npm |
| `object-treeify` | 1.1.33 | npm |
| `on-finished` | 2.4.1 | npm |
| `onetime` | 5.1.2 | npm |
| `onetime` | 7.0.0 | npm |
| `open` | 8.4.2 | npm |
| `open` | 11.0.2 | npm |
| `ora` | 8.2.0 | npm |
| `p-limit` | 2.3.0 | npm |
| `p-locate` | 3.0.0 | npm |
| `p-try` | 2.2.0 | npm |
| `packageurl-python` | 0.17.6 | PyPI |
| `parent-module` | 1.0.1 | npm |
| `parse-json` | 5.2.0 | npm |
| `parse-ms` | 4.0.0 | npm |
| `parseurl` | 1.3.3 | npm |
| `path-browserify` | 1.0.1 | npm |
| `path-exists` | 3.0.0 | npm |
| `path-key` | 4.0.0 | npm |
| `path-key` | 3.1.1 | npm |
| `path-to-regexp` | 8.4.2 | npm |
| `picomatch` | 4.0.7 | npm |
| `picomatch` | 2.3.2 | npm |
| `pillow` | 12.3.0 | PyPI |
| `pip` | 26.2.1 | PyPI |
| `pip-requirements-parser` | 32.0.1 | PyPI |
| `pkce-challenge` | 5.0.1 | npm |
| `pkg-up` | 3.1.0 | npm |
| `platformdirs` | 4.11.8 | PyPI |
| `pluggy` | 1.6.0 | PyPI |
| `postcss` | 8.5.23 | npm |
| `postcss` | 8.5.28 | npm |
| `postcss-selector-parser` | 7.1.6 | npm |
| `powershell-utils` | 0.2.1 | npm |
| `powershell-utils` | 0.1.0 | npm |
| `pretty-ms` | 9.3.1 | npm |
| `prompts` | 2.4.2 | npm |
| `proxy-addr` | 2.0.7 | npm |
| `pydantic` | 2.13.5 | PyPI |
| `pydantic-settings` | 2.15.0 | PyPI |
| `pydantic_core` | 2.46.5 | PyPI |
| `PyJWT` | 2.13.0 | PyPI |
| `pyparsing` | 3.3.2 | PyPI |
| `pytest` | 8.4.2 | PyPI |
| `python-docx` | 1.2.0 | PyPI |
| `python-pptx` | 1.0.2 | PyPI |
| `PyYAML` | 6.0.3 | PyPI |
| `queue-microtask` | 1.2.3 | npm |
| `range-parser` | 1.3.0 | npm |
| `raw-body` | 3.0.2 | npm |
| `react` | 19.2.8 | npm |
| `react-dom` | 19.2.8 | npm |
| `recast` | 0.23.21 | npm |
| `require-from-string` | 2.0.2 | npm |
| `reselect` | 5.3.0 | npm |
| `resolve-from` | 4.0.0 | npm |
| `restore-cursor` | 5.1.0 | npm |
| `reusify` | 1.1.0 | npm |
| `rich` | 15.0.0 | PyPI |
| `router` | 2.2.0 | npm |
| `ruff` | 0.16.7 | PyPI |
| `run-applescript` | 7.1.0 | npm |
| `run-parallel` | 1.2.0 | npm |
| `safer-buffer` | 2.1.2 | npm |
| `scheduler` | 0.27.0 | npm |
| `send` | 1.2.1 | npm |
| `sentry-sdk` | 2.69.2 | PyPI |
| `serve-static` | 2.2.1 | npm |
| `shadcn` | 4.21.0 | npm |
| `shebang-command` | 2.0.0 | npm |
| `shebang-regex` | 3.0.0 | npm |
| `side-channel` | 1.1.1 | npm |
| `side-channel-list` | 1.0.1 | npm |
| `side-channel-map` | 1.0.1 | npm |
| `side-channel-weakmap` | 1.0.2 | npm |
| `sisteransi` | 1.0.5 | npm |
| `smart-buffer` | 4.2.0 | npm |
| `socks` | 2.8.10 | npm |
| `sonner` | 2.0.8 | npm |
| `SQLAlchemy` | 2.0.52 | PyPI |
| `statuses` | 2.0.2 | npm |
| `stdin-discarder` | 0.2.2 | npm |
| `string-width` | 7.2.0 | npm |
| `strip-ansi` | 7.2.0 | npm |
| `strip-ansi` | 7.2.0 | npm |
| `strip-ansi` | 6.0.1 | npm |
| `strip-bom` | 3.0.0 | npm |
| `strip-final-newline` | 2.0.0 | npm |
| `strip-final-newline` | 4.0.0 | npm |
| `styled-jsx` | 5.1.6 | npm |
| `systeminformation` | 5.33.9 | npm |
| `tiny-invariant` | 1.3.3 | npm |
| `to-regex-range` | 5.0.1 | npm |
| `toidentifier` | 1.0.1 | npm |
| `tomli` | 2.4.1 | PyPI |
| `tomli_w` | 1.2.0 | PyPI |
| `ts-morph` | 26.0.0 | npm |
| `tsconfig-paths` | 4.2.0 | npm |
| `tw-animate-css` | 1.4.0 | npm |
| `type-is` | 2.1.0 | npm |
| `typing-inspection` | 0.4.4 | PyPI |
| `undici` | 7.29.1 | npm |
| `unicorn-magic` | 0.3.0 | npm |
| `universalify` | 2.0.1 | npm |
| `unpipe` | 1.0.0 | npm |
| `update-browserslist-db` | 1.3.2 | npm |
| `urllib3` | 2.7.0 | PyPI |
| `use-sync-external-store` | 1.6.0 | npm |
| `util-deprecate` | 1.0.2 | npm |
| `vary` | 1.1.2 | npm |
| `watchfiles` | 1.2.0 | PyPI |
| `wcwidth` | 0.8.3 | PyPI |
| `wsl-utils` | 1.0.0 | npm |
| `yocto-spinner` | 1.2.2 | npm |
| `yoctocolors` | 2.2.0 | npm |
| `zod` | 3.25.76 | npm |
| `zod` | 4.5.4 | npm |

## Apache-2.0（27 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `@img/sharp-linux-arm` | 0.35.4 | npm |
| `@img/sharp-linux-arm64` | 0.35.4 | npm |
| `@img/sharp-linux-ppc64` | 0.35.4 | npm |
| `@img/sharp-linux-riscv64` | 0.35.4 | npm |
| `@img/sharp-linux-s390x` | 0.35.4 | npm |
| `@img/sharp-linux-x64` | 0.35.4 | npm |
| `@img/sharp-linuxmusl-arm64` | 0.35.4 | npm |
| `@img/sharp-linuxmusl-x64` | 0.35.4 | npm |
| `@swc/helpers` | 0.5.23 | npm |
| `baseline-browser-mapping` | 2.11.21 | npm |
| `bcrypt` | 4.3.0 | PyPI |
| `CacheControl` | 0.14.4 | PyPI |
| `class-variance-authority` | 0.7.1 | npm |
| `cyclonedx-python-lib` | 11.12.0 | PyPI |
| `detect-libc` | 2.1.2 | npm |
| `human-signals` | 2.1.0 | npm |
| `human-signals` | 8.0.1 | npm |
| `license-expression` | 30.4.4 | PyPI |
| `msgpack` | 1.2.2 | PyPI |
| `pip_api` | 0.0.35 | PyPI |
| `pip_audit` | 2.10.1 | PyPI |
| `py-serializable` | 2.1.0 | PyPI |
| `python-multipart` | 0.0.32 | PyPI |
| `requests` | 2.34.2 | PyPI |
| `sharp` | 0.35.4 | npm |
| `sortedcontainers` | 2.4.0 | PyPI |
| `tzdata` | 2026.3 | PyPI |

## BSD-2-Clause（10 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `boolean.py` | 5.0 | PyPI |
| `dotenv` | 17.4.2 | npm |
| `esprima` | 4.0.1 | npm |
| `json-schema-typed` | 7.0.3 | npm |
| `json-schema-typed` | 8.0.2 | npm |
| `prettytable` | 3.18.0 | PyPI |
| `Pygments` | 2.21.0 | PyPI |
| `pypdf` | 6.18.0 | PyPI |
| `stringify-object` | 5.0.0 | npm |
| `xlsxwriter` | 3.2.9 | PyPI |

## BSD-3-Clause（19 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `@dotenvx/dotenvx` | 1.75.1 | npm |
| `@dotenvx/primitives` | 0.8.0 | npm |
| `click` | 8.5.0 | PyPI |
| `colorama` | 0.4.6 | PyPI |
| `diff` | 8.0.4 | npm |
| `fast-uri` | 3.1.7 | npm |
| `httpcore` | 1.0.9 | PyPI |
| `httpx` | 0.28.1 | PyPI |
| `idna` | 3.19 | PyPI |
| `lxml` | 6.1.3 | PyPI |
| `MarkupSafe` | 3.0.3 | PyPI |
| `python-dotenv` | 1.2.3 | PyPI |
| `qs` | 6.16.0 | npm |
| `reportlab` | 4.5.1 | PyPI |
| `source-map` | 0.6.1 | npm |
| `source-map-js` | 1.2.1 | npm |
| `starlette` | 1.6.0 | PyPI |
| `uvicorn` | 0.52.4 | PyPI |
| `websockets` | 17.1 | PyPI |

## ISC（25 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `dnspython` | 2.8.0 | PyPI |
| `electron-to-chromium` | 1.5.423 | npm |
| `fastq` | 1.20.3 | npm |
| `glob-parent` | 5.1.2 | npm |
| `glob-parent` | 5.1.2 | npm |
| `graceful-fs` | 4.2.11 | npm |
| `inherits` | 2.0.4 | npm |
| `isexe` | 2.0.0 | npm |
| `lru-cache` | 5.1.1 | npm |
| `lucide-react` | 1.42.0 | npm |
| `once` | 1.4.0 | npm |
| `picocolors` | 1.1.1 | npm |
| `semver` | 7.8.5 | npm |
| `semver` | 6.3.1 | npm |
| `semver` | 7.8.5 | npm |
| `setprototypeof` | 1.2.0 | npm |
| `signal-exit` | 3.0.7 | npm |
| `signal-exit` | 4.1.0 | npm |
| `typing_extensions` | 4.16.0 | PyPI |
| `validate-npm-package-name` | 7.0.2 | npm |
| `which` | 4.0.0 | npm |
| `which` | 2.0.2 | npm |
| `wrappy` | 1.0.2 | npm |
| `yallist` | 3.1.1 | npm |
| `zod-to-json-schema` | 3.25.2 | npm |

## LGPL-3.0-only（2 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `psycopg` | 3.3.5 | PyPI |
| `psycopg-binary` | 3.3.5 | PyPI |

## LGPL-3.0-or-later（8 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `@img/sharp-libvips-linux-arm` | 1.3.3 | npm |
| `@img/sharp-libvips-linux-arm64` | 1.3.3 | npm |
| `@img/sharp-libvips-linux-ppc64` | 1.3.3 | npm |
| `@img/sharp-libvips-linux-riscv64` | 1.3.3 | npm |
| `@img/sharp-libvips-linux-s390x` | 1.3.3 | npm |
| `@img/sharp-libvips-linux-x64` | 1.3.3 | npm |
| `@img/sharp-libvips-linuxmusl-arm64` | 1.3.3 | npm |
| `@img/sharp-libvips-linuxmusl-x64` | 1.3.3 | npm |

## MPL-2.0（2 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `certifi` | 2026.7.22 | PyPI |
| `pathspec` | 1.1.1 | PyPI |

## 0BSD（1 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `tslib` | 2.8.1 | npm |

## Apache-2.0 OR BSD-2-Clause（1 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `packaging` | 26.3 | PyPI |

## BlueOak-1.0.0（2 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `isexe` | 3.1.5 | npm |
| `minimatch` | 10.2.6 | npm |

## CC-BY-4.0（1 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `caniuse-lite` | 1.0.30001810 | npm |

## PSF-2.0（1 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `defusedxml` | 0.7.1 | PyPI |

## Python-2.0（1 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `argparse` | 2.0.1 | npm |

## Unlicense（1 个）

| 组件 | 版本 | 来源 |
|---|---|---|
| `email-validator` | 2.3.0 | PyPI |

---

## 维护说明

本文件由依赖扫描生成，**应在依赖变更后重新生成**：

```bash
# 后端（在 backend/.venv 内）
python -m piplicenses --format=json --with-urls
# 前端（解析 package-lock.json 生产依赖 + 镜像内 standalone 实际依赖）
```

许可全文：各组件完整许可文本见其包内 LICENSE 文件，或对应官方仓库。
对于本文件可能存在的识别偏差（例如包内未声明许可、双许可情形），以组件官方仓库的声明为准。
