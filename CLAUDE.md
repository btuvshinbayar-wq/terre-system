# TED — Claude-д зориулсан заавар

Энэ project бол **TED**: Windows дээр ажилладаг хувийн AI туслах (өмнөх нэрс "Terre System", "Jarvis" — эдгээрийг ашиглахгүй).
Эзэн нь Tuvshuu — сургалтын менежер, програм хөгжүүлэлтийг AI-тай хамт зохион байгуулдаг (мэргэжлийн хөгжүүлэгч биш).
Харилцаа **монгол хэлээр**. Тайлбарыг товч, алхам алхмаар.
TED өөрөө эзэнд **англиар** мэдээлнэ (`language: en` — эзэн англи хэлээ сайжруулж байгаа): «Good morning, Sir», нэр хэлэхгүй.
Тушаалыг англи/монголоор хүлээж авна. Мэйлийн хариу ноорог ирсэн мэйлийн хэлээр. School Manager-ийн утгууд монголоор.

## Байнгын шаардлагууд
- **Нэр:** "TED" (монголоор «Тэд», дуудах үг «Хэй Тэд»). "Terre", "Jarvis" гэж хэзээ ч бүү нэрлэ. Харин дотоод техникийн
  нэрс (Python багц `terre`, repo `terre-system`, `%APPDATA%\Terre System`, `C:\Program Files\Terre System`,
  `Documents\Terre`, `%APPDATA%\TerreBridge`, keyring `TerreSystem-*`) хэвээр — солих нь тохиргоо, нэвтрэлт, холболтыг эвдэнэ.
- **Аюулгүй байдал:** мэйл, мессеж хэзээ ч автоматаар илгээхгүй — үргэлж хэрэглэгчийн товчоор. Файл хэзээ ч устгахгүй, зөвхөн зөөнө,
  бүх үйлдэл журналд буцаах боломжтой байна. Нууц үг, token-ыг config.yaml-д биш Windows Credential Manager (keyring)-д.
- **School Manager** = эзний өөрийн програм (repo `btuvshinbayar-wq/school-manager`). Эзэн зөвхөн **Lite (Neutralino)** хувилбар
  ашигладаг. Firebase / Smart Report-тэй ХОЛБОГДОХГҮЙ. Холболт нь `src/utils/terreBridge.ts` — файлын шуудангийн хайрцаг
  (`%APPDATA%\TerreBridge\school-manager.json` + `school-manager\inbox|outbox`; мэдэгдэл "🤖 TED: …"), салбар `terre-bridge-lite`
  (patch: `school-manager-terre-bridge.patch`). Өгөгдөл: `sm-data-mirror.json` (эзний хавтас `D:\work\2026-2027\SchoolManager-Data`).
  Лицензийн логикт хүрэхгүй, хуучин лицензийн кодтой нийцтэй байлгана.
- **Зохиомол нэр, өгөгдөл хэрэггүй:** School Manager-т хамаарах демо/жишээ өгөгдөл үүсгэхгүй, дутуу утгыг таамаглаж бөглөхгүй.
- **Зардал:** Gemini — ангилахад `gemini-2.5-flash-lite`, ноорогт `gemini-3.5-flash-lite` (2.5-flash 2026-12-01-нд зогссон, `brain.RETIRED`), бодох токен хамгийн бага (2.5: `thinking_budget=0`, 3.x: `thinking_level="minimal"`, temperature илгээхгүй). Токен хэмнэх
  (багц ангилал, дүрмээр урьдчилан шүүх) нь чухал.
- **Хэрэглэгчийн туршлага:** хөдөлгөөнт, Iron Man маягийн HUD самбар. Шинэ UI нэмэхдээ одоогийн хэв маягийг (cyan, reactor,
  slideIn/rise анимаци, toast) дагана.
- **Түгээлт:** `installer/` дахь NSIS-ээр `TerreSystem-Setup-x.y.z.exe` (installer-ийн нэр, Эхлэх цэсийн нэрийг дараагийн хувилбарт TED болгоно). Python суулгах шаардлагагүй байх ёстой.

- **Шинэчлэлт = `main` салбар.** Эзэн "Update TED" товчоор (`updater.py`) `main`-ийг шууд суулгадаг. Тиймээс `main` руу зөвхөн тест
  давсан кодыг оруулна. Хэрэглэгчид мэдэгдэх өөрчлөлт бүрд `terre/changelog.json`-ийн ДЭЭД талд шинэ хувилбар нэмнэ (en, mn ижил тооны,
  энгийн үгтэй мөр). Шинэчлэгч Python сан суулгадаггүй: шинэ сан хэрэгтэй бол заавал биш (lazy import) болго, эсвэл шинэ Setup гарга.
  `terre/`, `web/`-ээс гадуурх файлд TED найдах ёсгүй.
- **Найдвартай ажиллагаа:** буцаалт жинхэнэ мэйл дээр хийгдэх ёстой — чадахгүй бол алдаа гарга, худлаа "буцаалаа" гэж бүү бич
  (`engine._revert`). Gemini тасарсан үед мэйлийг "чухал биш" гэж бүү шийд (`brain.provisional` → `engine._retriage`).
  "Өнөөдөр ямар ажилтай" гэсэн хариуг Gemini биш `agenda.py` өгөгдлөөс угсарна (самбарын тоотой үргэлж таарах ёстой). Дансны
  аюулгүй байдлын мэйлийг `brain.is_security` дүрмээр яаралтай болгоно — "чухал биш" рүү хэзээ ч бүү оруул.
  Хуваарьт ажлыг яг минутаар бүү тулга (`engine._sched_missed` алгассаныг нөхнө).

## Бүтэц (товч)
- `wake.py` дуудах үг «Хэй Тэд» (Vosk, offline) → тушаалыг Gemini-ээр ойлгож биелүүлнэ
- `terre/main.py` FastAPI (127.0.0.1:8765, токен cookie хамгаалалт), `engine.py` гол мөчлөг, `brain.py` Gemini
- `connectors/`: gmail, gcal, gchat, outlook, imap_mail, telegram (Telethon), school_manager (файлын хайрцаг + mirror унших)
- `files.py`, `organizer.py` файл/хавтас цэгцлэх; `search.py` FTS5 хайлт; `tasks.py`, `calendar_write.py`;
  `updater.py` нэг товчоор шинэчлэх (helper + админ install процесс); `dayreport.py`; `journal.py` (буцаах); `health.py`; `learn.py`; `telegram_bot.py`; `desktop.py` (tray, товчлол, toast, Edge app цонх)
- `web/index.html` самбар (Нүүр = HUD: TED реактор төвд + зангилаанууд, drawer, дуут dock; Ажил/Файл/Систем табууд)
- `talk.py` бүх сувгийн (самбар, дуу, Telegram) нэг яриа, 15 минутын санах ой — тушаал ойлгуулахдаа үргэлж `talk.plan()`-ыг дууд;
  `coach.py` + `phrases.json` English coach (засвар нь `plan_command`-ын `better`/`tip`-ээр ирнэ, тусдаа Gemini дуудлага хийхгүй)
- Дуугаар: `"confirm": True` тушаал (бусдад хүрдэг) хэзээ ч дуугаар ажиллахгүй; `"ask": True` тушаал "yes"-ийг хүлээнэ. "Hey Ted"-ээс
  өмнө сонсохгүй байх нь эзний хатуу шаардлага — үргэлжлүүлэн сонсох нь зөвхөн TED хариулсны дараах 6 секунд, эсвэл эзэн өөрөө “keep listening” гэж асаасан үед
- **Компьютер удирдах:** `pc.py` (тушаал ойлгох, аюулгүйн дүрэм, гүйцэтгэх) + `winctl.py` (Windows-ийн доод давхарга, зөвхөн ctypes) + `reminders.py`.
  Дараалал: `pc.parse` (эндээ, Gemini-гүй) → `pc.looks_like` бол `brain.plan_pc` → ерөнхий `plan_command` (`{"type":"pc"}`). `plan_pc`-ийн prompt-д
  мэйл, файлын агуулга ХЭЗЭЭ Ч бүү оруул (гаднын бичвэр компьютер удирдаж болохгүй); алхам бүр `check_steps`-ээр шүүгдэнэ. Мэйл/чатын Send, Enter,
  файл устгах, командын цонх, нууц үгийн талбар — хориотой; `risky()` нь “yes” хүлээнэ; Telegram-аас зөвхөн түгжих, сануулга.
  **Эзэн ихэнхдээ МОНГОЛООР тушаал өгдөг.** Монгол хэвүүд `pc_mn.py` (үйл үгийг үндсэнд буулгаад `canon` тулгана); шинэ хэлбэр бүрийг
  `tests/mn_commands.txt`-д, андуурч болохгүй өгүүлбэрийг `tests/mn_other.txt`-д нэм. Англи Vosk загвар монгол яриаг итгэлтэйгээр утгагүй англи болгодог
  тул Gemini түлхүүртэй үед чөлөөт англи танилтыг бүү ашигла (`main._transcribe`). `stt.learn` ойлгосон энгийн монгол тушаал яаж СОНСОГДСОН-ыг
  (бичлэгийг биш) `voice_learned`-д хадгалж, дараа нь offline таньна; “буруу” → `stt.forget_last`; заах дэлгэц `/api/voice/teach`, жагсаалт `pc_mn.TEACH`.
  Дуу: `stt.command` бүтэн бичлэг `pc.phrases()`-тэй яг таарахыг шаардана — шинэ энгийн тушаал нэмбэл `_SIMPLE`-д, жишээг `web/index.html` `VC`-д нэм.
  “Keep listening” (`wake._control`) зөвхөн эзэн хэлэхэд асна, зөвхөн offline загвар сонсоно, 2 минут чимээгүй бол унтарна
- `i18n.py` самбарын англи шошго (дотоод нэр монголоор), `stt.py` англи тушаалыг offline (Vosk) таних, `web/quick.html` товчлолын жижиг цонх
- Суулгасан хувилбарт тохиргоо, өгөгдөл `%APPDATA%\Terre System\` (`installed.flag` байгаа үед)

## Хөгжүүлэх
- Демо: `config.yaml`-д `demo_mode: true` → `python -m terre` (холболтгүйгээр бүх зүйл ажиллана)
- Тест: `python -m pytest -q tests` — өөрчлөлт бүрийн өмнө, дараа. `test_imap_live.py` нь localhost:9993 дээр Gmail шиг хавтастай
  IMAP сервер (Dovecot) байвал л ажиллана, үгүй бол алгасна. `test_updater.py` жинхэнэ процессоор ≈45 сек; Windows Python-оор
  (Wine) бас ажиллана — `TED_TEST_HOME`-д `python\pythonw.exe`-тэй хавтас өгнө
- `test_windows_live.py` жинхэнэ Notepad удирддаг: зөвхөн Windows Python + `TED_TEST_GUI=1` (Wine + Xvfb дээр ажиллуулна, эзний компьютер дээр БҮҮ)
- Шалгалт: `python -m py_compile terre/*.py terre/connectors/*.py`, демо горимоор сервер асааж самбарыг браузераар шалгах
- Дэлгэрэнгүй: `docs/PROJECT.md`
