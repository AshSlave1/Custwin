# Third-party notices

## VeneerThemeHook.dll, VeneerThemeProxy.dll (theme hook)

The `x64/`, `x86/`, `proxy-x64/` and `proxy-x86/` folders of this distribution
contain two native DLLs used by the optional `.msstyles` theme hook:

- `VeneerThemeHook.dll` — derived from SecureUxTheme 4.0.0
  (<https://github.com/namazso/SecureUxTheme>, author namazso);
- `VeneerThemeProxy.dll` — derived from the ThemeUiProxy part of the same
  project.

Both are distributed under the **GNU Lesser General Public License, version
2.1** (LGPL-2.1). A copy of the license is in `licenses/COPYING.LGPL-2.1`.

Modifications made for Veneer (file names, headers, event name, debug prefix,
proxy CLSID path) and the full source code of both DLLs are in the
`native/` directory of the public repository:

<https://github.com/AshSlave1/Custwin/tree/main/native>

The DLLs are separate files and can be replaced by any build made from that
source, as allowed by LGPL-2.1. The rest of Veneer (Python UI, Rust core) is
MIT-licensed and is not linked to the LGPL code.

## phnt headers

`native/phnt/` vendors Process Hacker Native API headers (MIT, see
`native/phnt/LICENSE`). They are build-time headers only and are not part of
this distribution.
