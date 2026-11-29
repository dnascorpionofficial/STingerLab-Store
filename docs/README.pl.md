# STingerLab Store

[English](../README.md) | [العربية](README.ar.md) | [Français](README.fr.md) | [日本語](README.ja.md) | **Polski** | [Português (Brasil)](README.pt-BR.md) | [简体中文](README.zh-CN.md)

`modules.json` jest generowany przez GitHub Actions na podstawie `repos.txt`. Dodaj ten link w aplikacji tylko raz:

`https://github.com/dnascorpionofficial/STingerLab-Store`

## Dodawanie modułu

- `owner/name`
- `https://github.com/owner/name`
- `https://github.com/owner/name.git`
- dowolny z powyższych formatów, po którym następuje `| Category`

## Zgłaszanie modułu

Chcesz, aby moduł znalazł się w sklepie? Wyślij pull request.

1. Zrób fork tego repozytorium.
2. Dodaj jedną linię do `repos.txt` w dowolnym z powyższych formatów, na przykład `owner/name | Category`.
3. Otwórz pull request zmieniający tylko `repos.txt`.

Po scaleniu GitHub Actions automatycznie odbuduje `modules.json` i ikonę. Nie edytuj ręcznie `modules.json` ani `icons/`. Lista jest numerowana i sortowana automatycznie, więc Twoją linię można umieścić w dowolnym miejscu.

### Wymagania

- Moduł znajduje się w publicznym repozytorium GitHub.
- Jego najnowsze wydanie (pre-release są uwzględniane, wersje robocze pomijane) ma dołączony plik `.zip` modułu.
- `module.prop` znajduje się w katalogu głównym tego pliku zip.
- Jeśli wydanie zawiera kilka plików zip, te o nazwach przypominających source, src, symbols, mapping lub sample są pomijane.
- Opcjonalnie: dodaj `icon.png` (lub `.jpg` / `.webp`, do 512 KB) do katalogu głównego pliku zip albo ustaw `icon=` w `module.prop`, aby w sklepie pojawiła się ikona.

## Wiele plików zip w jednym wydaniu

Jeśli wydanie zawiera kilka plików `.zip` (arm64 / arm7, lite / stable, ...), każdy z nich jest wymieniony
w `assets` w `modules.json`:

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

`zipUrl`, `size` i `sha256` nadal opisują pierwszy plik zip, dzięki czemu starsze wersje aplikacji nadal działają.
Aplikacja wyświetla wybór, gdy `assets` zawiera więcej niż jeden wpis. Ręcznie napisane repozytoria mogą używać tego samego formatu.
