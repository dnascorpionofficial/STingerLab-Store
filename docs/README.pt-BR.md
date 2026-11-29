# STingerLab Store

[English](../README.md) | [العربية](README.ar.md) | [Français](README.fr.md) | [日本語](README.ja.md) | [Polski](README.pl.md) | **Português (Brasil)** | [简体中文](README.zh-CN.md)

O `modules.json` é gerado pelo GitHub Actions a partir do `repos.txt`. Adicione este link no app uma única vez:

`https://github.com/dnascorpionofficial/STingerLab-Store`

## Adicionar um módulo

- `owner/name`
- `https://github.com/owner/name`
- `https://github.com/owner/name.git`
- qualquer um dos formatos acima seguido de `| Category`

## Contribuir com um módulo

Quer um módulo na loja? Envie um pull request.

1. Faça um fork deste repositório.
2. Adicione uma linha ao `repos.txt` usando qualquer formato acima, por exemplo `owner/name | Category`.
3. Abra um pull request que altere somente o `repos.txt`.

Depois que for mesclado, o GitHub Actions reconstrói o `modules.json` e o ícone automaticamente. Não edite `modules.json` nem `icons/` manualmente. A lista é numerada e ordenada automaticamente, então sua linha pode ficar em qualquer lugar.

### Requisitos

- O módulo está em um repositório público do GitHub.
- A versão mais recente (pré-versões incluídas, rascunhos ignorados) tem um `.zip` do módulo anexado.
- O `module.prop` fica na raiz desse zip.
- Se uma versão tiver vários zips, os que têm nomes como source, src, symbols, mapping ou sample são ignorados.
- Opcional: adicione um `icon.png` (ou `.jpg` / `.webp`, até 512 KB) à raiz do zip, ou defina `icon=` no `module.prop`, para mostrar um ícone na loja.

## Vários zips por versão

Se uma versão traz vários arquivos `.zip` (arm64 / arm7, lite / stable, ...), todos eles são listados
em `assets` no `modules.json`:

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

`zipUrl`, `size` e `sha256` continuam descrevendo o primeiro zip, então versões antigas do app continuam funcionando.
O app mostra um seletor quando `assets` tem mais de uma entrada. Repositórios escritos à mão podem usar o mesmo formato.
