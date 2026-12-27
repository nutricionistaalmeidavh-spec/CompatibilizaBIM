# CompatibilizaBIM ACadSharp bridge

Native DWG bridge using ACadSharp 3.8.0 (MIT). Build with `dotnet publish -c Release`. The executable accepts `source.dwg payload.json [--dxf copy.dxf]`.

- `payload.json` is the stable Canonical CAD JSON contract. It is the fallback.
- `copy.dxf` keeps dimensions, block attributes, leaders and curves. The Core reads it with `ezdxf` and uses it when it holds everything the JSON has.
