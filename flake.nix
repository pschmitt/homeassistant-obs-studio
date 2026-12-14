{
  description = "Home Assistant custom component: OBS Studio";

  inputs.nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      forAllSystems = nixpkgs.lib.genAttrs [
        "x86_64-linux"
        "aarch64-linux"
      ];
    in
    {
      # pkgs.home-assistant-custom-components.obs_studio
      overlays.default = final: prev: {
        home-assistant-custom-components = prev.home-assistant-custom-components // {
          obs_studio = final.callPackage ./nix/package.nix { };
        };
      };

      packages = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          obs_studio = pkgs.callPackage ./nix/package.nix { };
          default = self.packages.${system}.obs_studio;
        }
      );

      formatter = forAllSystems (system: nixpkgs.legacyPackages.${system}.nixfmt);
    };
}
