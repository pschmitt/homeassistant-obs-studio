{
  lib,
  buildHomeAssistantComponent,
  home-assistant,
}:
let
  manifest = lib.importJSON ../custom_components/obs_studio/manifest.json;
  inherit (home-assistant) python3Packages;
in
buildHomeAssistantComponent {
  owner = "pschmitt";
  domain = "obs_studio";
  inherit (manifest) version;

  src = lib.fileset.toSource {
    root = ../.;
    fileset = ../custom_components;
  };

  dependencies = [
    python3Packages.obsws-python
    python3Packages.asyncssh
  ];

  meta = {
    description = "Home Assistant custom component: OBS Studio";
    homepage = "https://github.com/pschmitt/homeassistant-obs-studio";
    changelog = "https://github.com/pschmitt/homeassistant-obs-studio/releases";
    license = lib.licenses.gpl3Only;
    platforms = lib.platforms.linux;
  };
}
