# STingerLab Store

[English](../README.md) | **العربية** | [Français](README.fr.md) | [日本語](README.ja.md) | [Polski](README.pl.md) | [Português (Brasil)](README.pt-BR.md) | [简体中文](README.zh-CN.md)

يتم إنشاء `modules.json` بواسطة GitHub Actions من الملف `repos.txt`. أضف هذا الرابط في التطبيق مرة واحدة:

`https://github.com/dnascorpionofficial/STingerLab-Store`

## إضافة وحدة

- `owner/name`
- `https://github.com/owner/name`
- `https://github.com/owner/name.git`
- أي صيغة مما سبق متبوعة بـ `| Category`

## المساهمة بوحدة

هل تريد إضافة وحدة إلى المتجر؟ أرسل طلب دمج (Pull Request).

1. انسخ هذا المستودع (Fork).
2. أضف سطرًا واحدًا إلى `repos.txt` بإحدى الصيغ أعلاه، مثل `owner/name | Category`.
3. افتح طلب دمج يعدّل `repos.txt` فقط.

بعد الدمج، يعيد GitHub Actions إنشاء `modules.json` والأيقونة تلقائيًا. لا تعدّل `modules.json` أو `icons/` يدويًا. يتم ترقيم القائمة وترتيبها تلقائيًا، لذا يمكنك وضع سطرك في أي مكان.

### المتطلبات

- الوحدة موجودة في مستودع GitHub عام.
- آخر إصدار لها (بما في ذلك الإصدارات التجريبية، مع تخطي المسودات) يحتوي على ملف `.zip` للوحدة.
- يوجد `module.prop` في جذر ملف zip هذا.
- إذا كان الإصدار يحتوي على عدة ملفات zip، فسيتم تخطي الملفات التي تشبه أسماؤها source أو src أو symbols أو mapping أو sample.
- اختياري: أضف `icon.png` (أو `.jpg` / `.webp` بحجم يصل إلى 512 كيلوبايت) إلى جذر ملف zip، أو عيّن `icon=` في `module.prop`، لإظهار أيقونة في المتجر.

## عدة ملفات zip لكل إصدار

إذا كان الإصدار يتضمن عدة ملفات `.zip` (arm64 / arm7 أو lite / stable ...) فسيتم إدراج كل منها
ضمن `assets` في `modules.json`:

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

تظل `zipUrl` و`size` و`sha256` تصف أول ملف zip، لذا تستمر إصدارات التطبيق الأقدم في العمل.
يعرض التطبيق قائمة اختيار عندما يحتوي `assets` على أكثر من عنصر. يمكن للمستودعات المكتوبة يدويًا استخدام الصيغة نفسها.
