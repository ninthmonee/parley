# Third-Party Notices

Parley
Copyright (c) 2026 Tianye (ninthmonee)

Parley's source code is licensed under the MIT License. This file lists the
third-party assets and software distributed with or used to build Parley.

## Fonts

- **Lora**, Copyright 2011 The Lora Project Authors
  (https://github.com/cyrealtype/Lora-Cyrillic), with Reserved Font Name
  "Lora". Licensed under the SIL Open Font License, Version 1.1. See
  [`apps/web/src/fonts/OFL-Lora.txt`](apps/web/src/fonts/OFL-Lora.txt).
- **DM Sans**, Copyright 2014 The DM Sans Project Authors
  (https://github.com/googlefonts/dm-fonts). Licensed under the SIL Open Font
  License, Version 1.1. See
  [`apps/web/src/fonts/OFL-DMSans.txt`](apps/web/src/fonts/OFL-DMSans.txt).

## Frontend dependencies

The following packages are used to build or run the web interface. Each is
licensed under the MIT License:

- React and React DOM
- React Icons
- Motion
- Vaul
- Sonner
- cmdk
- Radix UI Dialog
- Vite

The installed versions and complete transitive dependency list are recorded in
[`package-lock.json`](package-lock.json). Copyright notices
for each package are available in its corresponding `node_modules`
package.

## Runtime

The Python backend uses the following packages. Versions are declared in
[`apps/api/pyproject.toml`](apps/api/pyproject.toml); transitive dependencies
are resolved by pip.

- **FastAPI** (MIT), https://fastapi.tiangolo.com/
- **Starlette** (BSD-3-Clause), https://www.starlette.io/
- **Uvicorn** (BSD-3-Clause), https://www.uvicorn.org/
- **Pydantic** (MIT), https://docs.pydantic.dev/
- **AnyIO** (MIT), https://anyio.readthedocs.io/
- **HTTPX** (BSD-3-Clause), used by the test client,
  https://www.python-httpx.org/
- **Pytest** (MIT), used for tests, https://pytest.org/
