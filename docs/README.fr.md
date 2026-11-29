# STingerLab Store

[English](../README.md) | [العربية](README.ar.md) | **Français** | [日本語](README.ja.md) | [Polski](README.pl.md) | [Português (Brasil)](README.pt-BR.md) | [简体中文](README.zh-CN.md)

`modules.json` est généré par GitHub Actions à partir de `repos.txt`. Ajoutez ce lien une seule fois dans l'application :

`https://github.com/dnascorpionofficial/STingerLab-Store`

## Ajouter un module

- `owner/name`
- `https://github.com/owner/name`
- `https://github.com/owner/name.git`
- l'un des formats ci-dessus, suivi de `| Category`

## Proposer un module

Vous voulez un module dans le store ? Envoyez une pull request.

1. Faites un fork de ce dépôt.
2. Ajoutez une ligne à `repos.txt` avec l'un des formats ci-dessus, par exemple `owner/name | Category`.
3. Ouvrez une pull request qui ne modifie que `repos.txt`.

Une fois la pull request fusionnée, GitHub Actions reconstruit automatiquement `modules.json` et l'icône. Ne modifiez pas `modules.json` ni `icons/` à la main. La liste est numérotée et triée automatiquement : votre ligne peut être placée n'importe où.

### Prérequis

- Le module se trouve dans un dépôt GitHub public.
- Sa dernière version (préversions incluses, brouillons ignorés) comporte un `.zip` de module en pièce jointe.
- `module.prop` se trouve à la racine de ce zip.
- Si une version contient plusieurs zips, ceux dont le nom ressemble à source, src, symbols, mapping ou sample sont ignorés.
- Facultatif : ajoutez un `icon.png` (ou `.jpg` / `.webp`, jusqu'à 512 Ko) à la racine du zip, ou définissez `icon=` dans `module.prop`, pour afficher une icône dans le store.

## Plusieurs zips par version

Si une version fournit plusieurs fichiers `.zip` (arm64 / arm7, lite / stable, ...), chacun d'eux est listé
sous `assets` dans `modules.json` :

```json
"versions": [{
  "version": "v1.0",
  "versionCode": 100,
  "zipUrl": ".../module-arm64.zip",
  "assets": [
    { "name": "module-arm64.zip", "zipUrl": ".../module-arm64.zip", "size": 123, "sha256": "..." },
    { "name": "module-arm7.zip",  "zipUrl": ".../module-arm7.zip",  "size": 120, "sha256": "..." }
  ]
}]
```

`zipUrl`, `size` et `sha256` décrivent toujours le premier zip, les anciennes versions de l'application continuent donc de fonctionner.
L'application affiche un sélecteur lorsque `assets` contient plus d'une entrée. Les dépôts écrits à la main peuvent utiliser le même format.
