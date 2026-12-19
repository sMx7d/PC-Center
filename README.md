# 🛰️ PC Headquarters

**Control your Windows PC from Telegram: power, monitoring, apps, files, screenshots, and an AI that understands plain language and voice.**

🌍 Available in English and العربية. Other languages can be generated with AI.
📖 [العربية ↓](#-pc-headquarters-بالعربية)

---

## ✨ What it does
- ⚡ **Power**: shutdown, restart, sleep, lock, monitor off/on, Safe Mode, timers and schedules
- 📊 **Monitor**: CPU, RAM, disks, top processes, speedtest, "needs attention" checks
- 👁 **Your apps**: choose which apps to watch, get alerts when they start or stop, auto-close the ones you don't want
- 🎮 **Remote**: screenshots, volume, typing, hotkeys, launch any installed app by name
- 📁 **Files**: fetch, search and send files; receive files by just sending them to the bot
- 🤖 **AI**: "close Chrome and lower the volume", voice messages, explain errors, daily summaries
- 🔕 **Quiet when you want**: mute alerts or set quiet hours. Messages still arrive, silently.

## 🚀 Quick start (about 5 minutes)

1. **Create your bot.** In Telegram, open **@BotFather**, send `/newbot`, and copy the token it gives you.
2. **Install.** Download this project, open PowerShell in its folder, and run:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
   ```
3. **Add your token.** Open `.env` and paste the token after `TELEGRAM_TOKEN=`.
4. **Start it.** Run `run_debug.bat`. A **pairing window** appears on your PC with a code like `K7M-2QX`.
5. **Pair.** In Telegram, open your new bot and send `/pair K7M-2QX`. Done. Only you can use it now. 🎉

Optional: add `OPENAI_API_KEY` to `.env` to enable the AI features.

## 🧭 Using it
Send `/menu` and tap around; everything is a button. You can also type or speak to it in your own words.
A quick tour appears the first time you open it. ❓ **Help** explains each section.

## 🔐 Safety
- Only your Telegram account can use the bot. Strangers are ignored and you are alerted.
- Shutdown, restart, sleep and Safe Mode ask for confirmation.
- The AI asks before risky actions and logs everything it does.
- Read [SECURITY.md](SECURITY.md). **Your bot token is the key to your PC. Never share it.**

## 🌍 Languages
The bot follows your Telegram app language. Change it in **Admin → 🌍 Language**, or translate it with AI.
Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## 🧰 Troubleshooting
- **Nothing happens at logon:** run `run_debug.bat` and read the window.
- **Pairing code expired:** restart the bot to get a new one.
- **AI doesn't answer:** check `OPENAI_API_KEY` in `.env`.
- **Need help?** Admin → 🧰 Debug bundle, check it for private data, then attach it to an issue.

## 📜 License
GPL-2.0-or-later. See [LICENSE](LICENSE). Built on pyTelegramBotAPI (GPL-2.0).

---

# 🛰️ PC Headquarters (بالعربية)

**تحكّم بجهاز ويندوز من تيليجرام: الطاقة والمراقبة والتطبيقات والملفات ولقطات الشاشة، وذكاء اصطناعي يفهم كلامك ورسائلك الصوتية.**

## ✨ ماذا يفعل؟
- ⚡ **الطاقة**: إيقاف التشغيل، إعادة التشغيل، السكون، القفل، إطفاء الشاشة، الوضع الآمن، والمؤقتات والجدولة
- 📊 **المراقبة**: المعالج والذاكرة والأقراص وأكثر العمليات استهلاكًا وقياس السرعة
- 👁 **تطبيقاتك**: اختر التطبيقات التي تريد متابعتها، واستلم تنبيهًا عند تشغيلها أو إيقافها، وأغلق ما لا تريده تلقائيًا
- 🎮 **التحكم عن بُعد**: لقطات شاشة، الصوت، الكتابة، الاختصارات، وتشغيل أي تطبيق بالاسم
- 📁 **الملفات**: جلب الملفات والبحث عنها وإرسالها، واستقبال الملفات بإرسالها للبوت
- 🤖 **الذكاء الاصطناعي**: «أغلق Chrome وخفّض الصوت»، والرسائل الصوتية، وشرح الأخطاء، والملخص اليومي
- 🔕 **هدوء عند الحاجة**: اكتم التنبيهات أو حدّد ساعات الهدوء. الرسائل تصلك، لكن بصمت.

## 🚀 البداية السريعة (نحو 5 دقائق)
1. **أنشئ بوتك.** في تيليجرام افتح **@BotFather** وأرسل `/newbot` وانسخ التوكن.
2. **ثبّت البرنامج.** افتح PowerShell في مجلد المشروع وشغّل:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
   ```
3. **ضع التوكن.** افتح ملف `.env` والصق التوكن بعد `TELEGRAM_TOKEN=`.
4. **شغّل البرنامج.** شغّل `run_debug.bat`. ستظهر نافذة **للاقتران** على جهازك فيها رمز مثل `K7M-2QX`.
5. **اقترن.** في تيليجرام افتح بوتك وأرسل `/pair K7M-2QX`. تم! 🎉 لن يستطيع استخدامه غيرك.

اختياري: أضف `OPENAI_API_KEY` في `.env` لتفعيل ميزات الذكاء الاصطناعي.

## 🔐 الأمان
- حسابك وحده يستطيع استخدام البوت. الغرباء يُتجاهلون وتصلك تنبيهات بذلك.
- الإيقاف وإعادة التشغيل والسكون والوضع الآمن تطلب تأكيدًا.
- الذكاء الاصطناعي يسألك قبل الإجراءات الخطرة ويسجّل كل ما يفعله.
- اقرأ [SECURITY.md](SECURITY.md). **توكن البوت هو مفتاح جهازك، لا تشاركه أبدًا.**

## 🌍 اللغات
يتبع البوت لغة تطبيق تيليجرام لديك. غيّرها من **الإدارة ← 🌍 اللغة**، أو ترجمه بالذكاء الاصطناعي.
المساهمات مرحّب بها: انظر [CONTRIBUTING.md](CONTRIBUTING.md).

## 📜 الرخصة
GPL-2.0-or-later. انظر [LICENSE](LICENSE).
