"""Build a local VSIX from the two extension source files."""
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED


def build():
    root = Path(__file__).resolve().parent
    metadata = json.loads((root / "package.json").read_text(encoding="utf-8"))
    name = metadata["name"]
    version = metadata["version"]
    publisher = metadata["publisher"]
    engine = metadata["engines"]["vscode"]
    output = root.parent / "build" / f"{name}-{version}.vsix"
    output.parent.mkdir(exist_ok=True)
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}" />
    <DisplayName>Testify Browser Tabs</DisplayName>
    <Description>Open Testify builds in VS Code.</Description>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}" />
      <Property Id="Microsoft.VisualStudio.Code.ExecutesCode" Value="true" />
    </Properties>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code" /></Installation>
  <Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" /></Assets>
</PackageManifest>"""
    types = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="vsixmanifest" ContentType="text/xml"/>
  <Default Extension="json" ContentType="application/json"/>
  <Default Extension="js" ContentType="application/javascript"/>
</Types>"""
    with ZipFile(output, "w", ZIP_DEFLATED) as package:
        package.writestr("extension.vsixmanifest", manifest)
        package.writestr("[Content_Types].xml", types)
        for filename in ("extension.js", "package.json"):
            package.write(root / filename, "extension/" + filename)
    print(output)


if __name__ == "__main__":
    build()
