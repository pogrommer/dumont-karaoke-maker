/* Design tab: everything that decides how the track looks - the song text, its colours,
   the title card and the end card. A working copy of the style lives here per track, so
   switching tabs keeps unsaved edits; "Save" writes it through the server, which backs the
   file up and forks a style that other tracks share.

   Colours are offered, not free-picked: the cover is split into its main colours, each is
   laid out as a row of tones, and every tone is marked for whether it reads on the
   background and whether it goes with the colours already chosen. */

const DS = {};            // base -> { style, path, shared, dirty, spec, combo, sub }
let FONTS = null;         // [{file, family, sub, own}]
const FACES = {};         // file -> css family once loaded

/* ---------- strings (RU/EN) and help for this tab ---------- */
const DSTR = {
  ru: {
    title: "Оформление", save: "Сохранить оформление", saved: "сохранено", unsaved: "не сохранено",
    style_file: "стиль", shared: "этот стиль также у {0} тр. — при сохранении трек получит свою копию",
    no_style: "Стиль ещё не выбран — выберите на вкладке «Субтитры» исходный, оформление будет его копией.",
    subs_stale: "Оформление менялось после субтитров — чтобы оно попало в видео, создайте субтитры заново.",
    to_subs: "к субтитрам",
    s_text: "Текст", s_colors: "Цвета", s_title: "Титул", s_end: "Окончание", s_all: "Все поля Nomad",
    preview: "Превью", bg: "фон превью", bg_black: "чёрный", bg_cover: "обложка (затемнена)", bg_style: "цвет фона стиля",
    lines: "строк", refresh: "обновить", rendering: "рисую кадр…",
    g_font: "Шрифт", g_edge: "Обводка, тень, плашка", g_layout: "Раскладка", g_anim: "Анимация и индикаторы",
    g_glow: "Свечение спетого", g_bg: "Фон видео", g_tech: "Служебные",
    font: "шрифт", font_top: "Часто используемые", font_all: "Все шрифты", cyr: "есть кириллица", cyr_only: "только кириллица", weight: "толщина", bold_only: "только жирные", bold: "жирный: толстый штрих", bold_tag: "Ж", choose_font: "выбрать шрифт", font_search: "поиск шрифта", upload_font: "загрузить свой шрифт",
    sample: "Аа Яя Karaoke 123",
    auto: "Подобрать по обложке", other: "Другие цвета с обложки", combos: "Готовые сочетания",
    no_cover: "У трека нет обложки — загрузите её на вкладке «Старт».",
    slot_sung: "Спетое", slot_unsung: "Неспетое", slot_outline: "Обводка", slot_lead: "Индикаторы ожидания",
    slot_glow: "Свечение", slot_back: "Тень / плашка", slot_t_accent: "Титул: KARAOKE и исполнитель",
    slot_t_text: "Титул: название", slot_t_bg: "Титул: фон",
    g_song: "Текст песни", g_title_c: "Титул", g_chorus: "Припев (отдельные цвета)", g_singers: "Голоса (дуэт)",
    pick: "Цвета с обложки", pick_hint: "★ сочетается с выбранными · серым — плохо читается для этой роли",
    any: "любой цвет…", any_warn: "свой цвет без проверки сочетания",
    on_bg: "к фону", vs_sung: "к спетому", ok: "читается", weak: "слабо",
    w_unsung: "Неспетое плохо видно на фоне ({0}:1, нужно ≥ 3)", w_sung: "Спетое тускловато ({0}:1, нужно ≥ 7)",
    w_pair: "Спетое и неспетое слишком похожи ({0}:1, нужно ≥ 1.6) — заливку не разглядеть",
    w_lead: "Индикаторы ожидания не цветом спетого текста (договорённость: анимации ожидания — цветом спетого)", w_title: "{0}: контраст {1}:1, нужно ≥ 4.5",
    all_good: "Контраст и сочетание в порядке",
    same_lead: "индикаторы = спетое", none: "нет",
    t_mode: "титул", t_none: "без титула", t_inside: "входит в трек (первые секунды песни)", t_extra: "добавляет время к треку — пока не сделано",
    t_secs: "длительность, с", t_bg: "фон", t_bg_color: "цвет", t_bg_cover: "обложка во весь кадр",
    t_blur: "размытие", t_dim: "затемнение, %", t_margins: "поля, % ширины / высоты",
    t_karaoke: "Слово KARAOKE сверху", t_show: "показывать", t_text: "текст", t_fill: "размер букв, % от максимума",
    t_gap: "отступ под ним", t_cover: "Обложка", t_side: "сторона", left: "слева", right: "справа",
    t_size: "размер, px (0 = по высоте блока)", t_artist: "Исполнитель", t_titleel: "Название песни", t_extra_el: "Доп. строка",
    t_lines: "строки (каждая с новой строки)", t_case: "регистр", c_keep: "как есть", c_upper: "ВСЕ ЗАГЛАВНЫЕ", c_lower: "все строчные", c_title: "Каждое Слово",
    t_tracking: "межбуквенный, px", t_scale: "кегль, % от ширины колонки", t_px: "кегль, px (0 = авто)",
    t_outline: "обводка, px", t_outline_c: "цвет обводки", t_shadow: "тень: размытие", t_shadow_c: "цвет тени",
    t_shadow_xy: "тень: смещение x, y", t_colour: "цвет", t_block: "Колонка текста", t_align: "выравнивание",
    a_left: "по левому", a_center: "по центру", a_right: "по правому", t_equal: "все строки одной ширины",
    t_linegap: "межстрочный, px", t_save: "Сохранить титул", t_saved: "Титул сохранён: {0}",
    t_reset: "Сгенерировать заново", tt_head: "Титул",
    tt_handmade: "У трека уже есть титул, сделанный вручную (внизу «Текущий титул») — он не тронут. Сверху автоматический вариант: «Сохранить титул» заменит им старый (старый уйдёт в archive/).",
    tt_no_cover: "Обложки у трека нет — титул без неё. Обложку можно добавить на вкладке «Старт».", t_topratio: "верхнее поле / нижнее", t_cap: "высота букв, px (0 = по % от максимума)",
    t_lead: "межстрочный, доля высоты букв", t_entity: "исполнитель → название, × межстрочный",
    t_amax: "имя не выше названия, × (0 = без предела)",
    t_afill: "имя тянется по высоте до верха обложки",
    t_sy: "высота букв, × (ширина та же)",
    t_enth: "имя → название, в высотах названия (0 = по межстрочному)",
    t_pull: "имя сдвигается к центру во столько раз больше названия (0 = блок по центру)",
    t_fit: "ширина строк", f_line: "каждая строка во всю ширину", f_block: "общий кегль по самой длинной", f_fill: "во всю ширину блока",
    t_thumb: "Миниатюра 160×90 — так титул видно на YouTube", t_checks: "Проверки", t_prev_hide: "▴ Свернуть превью", t_prev_show: "▾ Показать превью",
    t_corner: "Текст заходит в правый нижний угол — там метка длительности YouTube",
    t_current: "Текущий титул", t_none_file: "титула пока нет",
    e_image: "Карточка окончания (рекламка)", e_upload: "загрузить картинку", e_secs: "длительность, с (≤ 5)",
    e_fade: "затемнение на стыках, с", e_tail: "чёрный перед карточкой, с", e_slavic: "Трек на славянском языке — по правилу карточки нет. Включить можно на вкладке «Сборка».",
    e_filter: "фильтр по имени", e_none: "без карточки",
    n_intro: "intro — штатный титул Nomad (не используется, если задана картинка титула)",
    n_end: "end — штатное окончание Nomad (не используется, если задана картинка)", n_cdg: "cdg — формат CDG",
    n_singers: "karaoke.singers — цвета голосов", n_json: "Весь стиль JSON", n_apply: "применить JSON", n_bad: "JSON с ошибкой",
    yes: "да", no: "нет",
  },
  en: {
    title: "Design", save: "Save design", saved: "saved", unsaved: "not saved",
    style_file: "style", shared: "{0} other track(s) use this style — saving gives this track its own copy",
    no_style: "No style chosen yet — pick a starting one on the Subtitles tab; the design is made on a copy of it.",
    subs_stale: "The design changed after the subtitles were made — create them again to get it into the video.",
    to_subs: "to subtitles",
    s_text: "Text", s_colors: "Colours", s_title: "Title card", s_end: "End card", s_all: "All Nomad fields",
    preview: "Preview", bg: "preview background", bg_black: "black", bg_cover: "cover (dimmed)", bg_style: "style background colour",
    lines: "lines", refresh: "refresh", rendering: "rendering a frame…",
    g_font: "Font", g_edge: "Outline, shadow, box", g_layout: "Layout", g_anim: "Animation and indicators",
    g_glow: "Glow on sung text", g_bg: "Video background", g_tech: "Technical",
    font: "font", font_top: "Most used", font_all: "All fonts", cyr: "has Cyrillic", cyr_only: "Cyrillic only", weight: "weight", bold_only: "bold only", bold: "bold: heavy stroke", bold_tag: "B", choose_font: "choose font", font_search: "search fonts", upload_font: "upload a font",
    sample: "Aa Яя Karaoke 123",
    auto: "Pick from cover", other: "Other cover colours", combos: "Ready combinations",
    no_cover: "This track has no cover — upload one on the Start tab.",
    slot_sung: "Sung", slot_unsung: "Unsung", slot_outline: "Outline", slot_lead: "Wait indicators",
    slot_glow: "Glow", slot_back: "Shadow / box", slot_t_accent: "Title: KARAOKE and artist",
    slot_t_text: "Title: song name", slot_t_bg: "Title: background",
    g_song: "Song text", g_title_c: "Title card", g_chorus: "Chorus (own colours)", g_singers: "Voices (duet)",
    pick: "Cover colours", pick_hint: "★ goes with the chosen ones · greyed — hard to read in this role",
    any: "any colour…", any_warn: "own colour, not checked for harmony",
    on_bg: "on bg", vs_sung: "vs sung", ok: "reads", weak: "weak",
    w_unsung: "Unsung text is hard to see ({0}:1, needs ≥ 3)", w_sung: "Sung text is dim ({0}:1, needs ≥ 7)",
    w_pair: "Sung and unsung are too alike ({0}:1, needs ≥ 1.6) — the fill won't show",
    w_lead: "Wait indicators are not in the sung colour (agreed: wait animations use the sung colour)", w_title: "{0}: contrast {1}:1, needs ≥ 4.5",
    all_good: "Contrast and harmony are fine",
    same_lead: "indicators = sung", none: "none",
    t_mode: "title", t_none: "no title", t_inside: "inside the track (first seconds of the song)", t_extra: "adds time to the track — not built yet",
    t_secs: "duration, s", t_bg: "background", t_bg_color: "colour", t_bg_cover: "cover, full frame",
    t_blur: "blur", t_dim: "darken, %", t_margins: "margins, % of width / height",
    t_karaoke: "KARAOKE word on top", t_show: "show", t_text: "text", t_fill: "letter size, % of maximum",
    t_gap: "gap below", t_cover: "Cover", t_side: "side", left: "left", right: "right",
    t_size: "size, px (0 = block height)", t_artist: "Artist", t_titleel: "Song title", t_extra_el: "Extra line",
    t_lines: "lines (one per row)", t_case: "case", c_keep: "as typed", c_upper: "UPPER", c_lower: "lower", c_title: "Title Case",
    t_tracking: "letter spacing, px", t_scale: "size, % of column width", t_px: "size, px (0 = auto)",
    t_outline: "outline, px", t_outline_c: "outline colour", t_shadow: "shadow blur", t_shadow_c: "shadow colour",
    t_shadow_xy: "shadow offset x, y", t_colour: "colour", t_block: "Text column", t_align: "alignment",
    a_left: "left", a_center: "centre", a_right: "right", t_equal: "all lines the same width",
    t_linegap: "line gap, px", t_save: "Save title card", t_saved: "Title card saved: {0}",
    t_reset: "Generate again", tt_head: "Title card",
    tt_handmade: "This track already has a hand-made title card (\"Current title card\" below) — it is untouched. Above is the automatic one: \"Save title card\" replaces the old card with it (the old one goes to archive/).",
    tt_no_cover: "The track has no cover, so the card goes without one. A cover can be added on the Start tab.", t_topratio: "top margin / bottom", t_cap: "letter height, px (0 = by % of maximum)",
    t_lead: "line gap, share of letter height", t_entity: "artist → title, × line gap",
    t_amax: "name at most × the title height (0 = no limit)",
    t_afill: "name stretched in height up to the sleeve top",
    t_sy: "letter height, × (same width)",
    t_enth: "name → title gap, in title heights (0 = by leading)",
    t_pull: "the name moves to the middle this many times as far as the title (0 = block centred)",
    t_fit: "line width", f_line: "every line full width", f_block: "one size, set by the longest", f_fill: "across the whole block",
    t_thumb: "160×90 thumbnail — how YouTube shows it", t_checks: "Checks", t_prev_hide: "▴ Hide preview", t_prev_show: "▾ Show preview",
    t_corner: "Text reaches the bottom-right corner — YouTube puts the duration there",
    t_current: "Current title card", t_none_file: "no title card yet",
    e_image: "End card (promo)", e_upload: "upload image", e_secs: "duration, s (≤ 5)",
    e_fade: "fade at the joins, s", e_tail: "black before the card, s", e_slavic: "Slavic-language track — by the rule there is no end card. It can be forced on the Build tab.",
    e_filter: "filter by name", e_none: "no card",
    n_intro: "intro — Nomad's stock title (unused when a title image is set)",
    n_end: "end — Nomad's stock end card (unused when an image is set)", n_cdg: "cdg — CDG format",
    n_singers: "karaoke.singers — per-voice colours", n_json: "Whole style JSON", n_apply: "apply JSON", n_bad: "JSON has an error",
    yes: "yes", no: "no",
  },
};
const dt = (k, ...a) => ((DSTR[LANG] || DSTR.ru)[k] ?? k).replace(/\{(\d)\}/g, (_, i) => a[i]);

const DHELP = {
  ru: {
    "d.tab": "Как выглядит видео: шрифт и цвета текста песни, титул в начале и карточка в конце. Всё пишется в файл стиля трека (styles/*.json, прежняя версия — копией .bak). Если стиль общий с другими треками, трек получает свою копию. После правки текста создайте субтитры заново — без этого видео соберётся по старому виду.",
    "d.preview": "Настоящий кадр, нарисованный тем же движком libass, что и при сборке, на строках этого трека: первая спета, во второй идёт заливка, остальные впереди. Свечение показано приблизительно. Окончательная проверка — по кадрам готового видео.",
    "d.font": "Шрифт текста песни. В списке все шрифты из fonts/ и из пакета Nomad, каждый написан сам собой. Свой TTF/OTF можно загрузить — он ляжет в fonts/ и сразу станет доступен и превью, и сборке.",
    "d.font_size": "Кегль в пунктах ASS при кадре 1920×1080. У Anton и других шрифтов с большим winAscent видимая высота меньше ожидаемой — подбирайте по превью, а не по цифре.",
    "d.case": "Регистр на экране. Лист хранится как есть, капс делает стиль.",
    "d.bold": "Жирное начертание, если у шрифта его нет — дорисовывается искусственно.",
    "d.spacing": "Дополнительный интервал между буквами, px.",
    "d.scale": "Растяжение букв по ширине и высоте, %.",
    "d.angle": "Поворот текста, градусы.",
    "d.border_style": "1 — обводка и тень вокруг букв; 3 — сплошная плашка под строкой цветом «тень/плашка».",
    "d.outline": "Толщина обводки, px. 0 — без обводки (по нашим правилам по умолчанию 0).",
    "d.shadow": "Смещение тени, px. 0 — без тени.",
    "d.back_color": "Цвет тени или плашки (при стиле 3). Прозрачность: 0 — невидимо, 255 — сплошное.",
    "d.center": "Центр блока строк в кадре, px. По X обычно 960 — середина кадра. Y задаёт строку, на которой центрируются страницы (используется, если фон занимает часть кадра).",
    "d.max_width": "Наибольшая ширина строки, px; длиннее — переносится.",
    "d.max_line_length": "Наибольшая длина строки в символах, после неё перенос.",
    "d.max_visible_lines": "Сколько строк страницы видно одновременно.",
    "d.top_padding": "Отступ первой строки от верха кадра, px.",
    "d.line_spacing": "Добавка к высоте строки, px: шаг строк = кегль + это значение.",
    "d.margins": "Поля ASS слева, справа и снизу/сверху, px.",
    "d.word_gap": "Ширина пробела между словами (множитель). Пусто — как в шрифте.",
    "d.fade": "Плавное появление и исчезание страниц, мс.",
    "d.post_roll": "Сколько секунд страница держится после последнего слова.",
    "d.pixel": "Квадратные пиксельные индикаторы ожидания (точки и полоса блоками) вместо гладких.",
    "d.glow": "Свечение спетых слов (glow_fx.py при сборке). Размытие — радиус ореола, усиление — яркость. Пусто — без свечения (по правилам ставится, только если просили).",
    "d.bg": "Фон под текстом, если нет видео-фона: цвет или картинка.",
    "d.tech": "Имя стиля в .ass и кодировка ASS. Менять не нужно.",
    "d.auto": "Цвета обложки делятся на основные, из них собираются сочетания для всех ролей с проверкой контраста: неспетое ≥ 3:1 к фону, спетое ≥ 7:1, спетое к неспетому ≥ 1.6:1, титул ≥ 4.5:1. «Подобрать» берёт лучшее, «Другие цвета» — следующее.",
    "d.slots": "Нажмите на цвет — откроются тона цветов обложки. ★ — сочетается с уже выбранными (тот же оттенок, соседний или противоположный), серые не проходят по контрасту для этой роли. «Любой цвет» — свой, без подсказок.",
    "d.lead": "Полоса вступления и точки перед строкой. По правилу 21.09 — цветом спетого текста.",
    "d.chorus": "Блок chorus в стиле: свои цвета и свечение на страницах припева.",
    "d.singers": "Цвета второго голоса и общих мест при сборке с голосами (--voices). Голос 1, совпадающий с основными цветами, меняется вместе с ними.",
    "d.t_mode": "Титул накладывается на первые секунды песни (до 5 с, затухание входит в них) — трек не удлиняется. «Без титула» — песня начинается из чёрного. Режим «добавляет время» пока не сделан: нужна правка сборки.",
    "d.t_karaoke": "По правилу титулов: KARAOKE сверху на всю ширину между полями, буквы ~75% от наибольшего размера, остаток ширины — межбуквенный интервал.",
    "d.t_margins": "Поля: не меньше 8% по горизонтали и 10% по вертикали — так YouTube ничего не обрежет. По умолчанию 10.4% (200 px) по бокам.",
    "d.t_topratio": "Верхнее поле 0.8 от нижнего: при равных низ кажется меньше — твёрдый край обложки читается ближе.",
    "d.t_cap": "Высота букв KARAOKE по самим буквам. На всех утверждённых титулах 100 px; ширина — от левого края обложки до правого края текста, остаток уходит в межбуквенный.",
    "d.t_lead": "Внутри одного имени или названия строки ближе (0.6), между исполнителем и названием — вдвое дальше.",
    "d.t_fit": "Имя в две строки — каждая во всю ширину блока (MARILYN / MANSON). Название — один кегль на все строки, по самой длинной (THERE IS / NO HEAVEN). «Во всю ширину блока» — строка растягивается до самой широкой из остальных (короткое имя над длинным названием), предел «имя не выше названия» к ней не применяется.",
    "d.t_reset": "Собрать титул заново, как в первый раз: строки из названия трека, цвет KARAOKE и имени — с обложки, раскладка по утверждённым титулам (поля 200 px, KARAOKE 100 px, обложка слева, текст до правого края KARAOKE, всё по центру). Ручные правки сбрасываются; сохраняется только по кнопке.",
    "d.tt_tab": "Титул собирается сам при первом заходе: исполнитель и название как введены при создании (кириллица остаётся кириллицей), цвет с обложки, раскладка по утверждённым титулам — и сразу сохраняется как «<трек> (Title).png» в папке трека. Стиль субтитров для этого не нужен; при сборке берётся именно этот титул. Всё можно поправить ниже и сохранить заново.",
    "d.t_el": "Каждая строка — отдельная строка на титуле. Кегль по умолчанию подбирается по ширине колонки; название песни должно быть самым крупным.",
    "d.t_thumb": "Титул уходит на YouTube миниатюрой. Если на 160×90 что-то не читается — увеличьте или разбейте на две строки.",
    "d.t_save": "Картинка 1920×1080 сохраняется как «<трек> (Title).png» в папке трека (прежняя уходит в archive/), стиль получает путь к ней, длительность и все настройки титула (блок title_card) — титул можно пересобрать потом.",
    "d.end": "Карточка в последние секунды песни (рекламка бара). Трек не удлиняется, если после последней строки есть 5 с; провал в чёрное на стыках. На славянских треках карточки нет.",
    "d.nomad": "Все поля стиля Nomad как есть. Штатные титул и окончание Nomad рисуют текст сами, но в нашей сборке используются готовые картинки — эти поля остаются для полноты и для штатного пайплайна.",
  },
  en: {
    "d.tab": "How the video looks: font and colours of the song text, the title card and the end card. Everything goes into the track's style file (styles/*.json, the previous version kept as .bak). A style shared with other tracks is copied first. After changing the text look, create the subtitles again.",
    "d.preview": "A real frame drawn by libass, the same renderer the build uses, on this track's lines: the first sung, the second filling, the rest ahead. The glow is approximate. The final check is frames from the finished video.",
    "d.font": "Song text font. Every font in fonts/ and in the Nomad package, each shown in itself. Upload your own TTF/OTF — it goes to fonts/ and both the preview and the build see it.",
    "d.font_size": "Size in ASS points on a 1920×1080 frame. Fonts with a tall winAscent (Anton) look smaller than the number — judge by the preview.",
    "d.case": "Case on screen; the sheet keeps its own.",
    "d.bold": "Bold; synthesised if the font has no bold face.",
    "d.spacing": "Extra space between letters, px.",
    "d.scale": "Stretch letters horizontally and vertically, %.",
    "d.angle": "Rotation, degrees.",
    "d.border_style": "1 — outline and shadow around letters; 3 — a solid box behind the line in the shadow/box colour.",
    "d.outline": "Outline width, px. 0 — none (our default).",
    "d.shadow": "Shadow offset, px. 0 — none.",
    "d.back_color": "Shadow or box colour. Alpha 0 = invisible, 255 = solid.",
    "d.center": "Centre of the line block, px. X is normally 960. Y is the line pages centre on (used when a background takes part of the frame).",
    "d.max_width": "Widest line, px; longer lines wrap.",
    "d.max_line_length": "Longest line in characters before a wrap.",
    "d.max_visible_lines": "How many lines of a page are visible at once.",
    "d.top_padding": "Distance of the first line from the top, px.",
    "d.line_spacing": "Added to the line height, px: line step = size + this.",
    "d.margins": "ASS margins left, right and vertical, px.",
    "d.word_gap": "Space between words (multiplier). Empty — the font's own.",
    "d.fade": "Fade pages in and out, ms.",
    "d.post_roll": "How long a page stays after its last word, s.",
    "d.pixel": "Square pixel wait indicators instead of smooth ones.",
    "d.glow": "Glow on sung words (glow_fx.py in the build). Blur is the halo radius, gain its brightness. Empty — no glow.",
    "d.bg": "Background under the text when there is no video background.",
    "d.tech": "Style name in the .ass and ASS encoding. No need to change.",
    "d.auto": "The cover is split into its main colours and combinations are built for every role with contrast checks: unsung ≥ 3:1 to the background, sung ≥ 7:1, sung to unsung ≥ 1.6:1, title ≥ 4.5:1. 'Pick' takes the best, 'Other colours' the next.",
    "d.slots": "Click a colour to see the tones of the cover colours. ★ goes with the colours already chosen, greyed ones fail contrast for this role. 'Any colour' is your own, unchecked.",
    "d.lead": "Intro bar and dots before a line. By the 21.09 rule they use the sung colour.",
    "d.chorus": "The style's chorus block: own colours and glow on chorus pages.",
    "d.singers": "Second voice and shared colours for builds with voices. Voice 1, when equal to the main colours, follows them.",
    "d.t_mode": "The card sits over the first seconds of the song (≤ 5 s, fade included); the track does not get longer. 'No title' starts from black. 'Adds time' is not built yet.",
    "d.t_karaoke": "By the title rule: KARAOKE across the full width between the margins, letters ~75% of the largest size, the rest of the width goes into letter spacing.",
    "d.t_margins": "At least 8% horizontally and 10% vertically so YouTube crops nothing. Default 10.4% (200 px) at the sides.",
    "d.t_topratio": "Top margin 0.8 of the bottom one: with equal margins the bottom looks smaller, the hard sleeve edge reads closer.",
    "d.t_cap": "Ink height of the KARAOKE letters. 100 px on every approved card; the width runs from the sleeve's left edge to the text's right edge, the rest goes into letter spacing.",
    "d.t_lead": "Lines of one name or title sit closer (0.6), artist to title twice as far.",
    "d.t_fit": "A two-line name: each line across the block (MARILYN / MANSON). The title: one size for all its lines, set by the longest (THERE IS / NO HEAVEN). \"Across the whole block\": the line stretches to the widest of the other lines (a short name over a long title); the \"name at most × title\" limit does not apply to it.",
    "d.t_reset": "Make the card again as on the first visit: lines from the track name, KARAOKE and name colour from the cover, the layout of the approved cards (200 px sides, KARAOKE 100 px, sleeve left, text to the right end of KARAOKE, all centred). Hand edits are dropped; nothing is saved until you press Save.",
    "d.tt_tab": "The card makes itself on the first visit: artist and title as typed when the track was created (Cyrillic stays Cyrillic), colour from the cover, the layout of the approved cards — and is saved at once as '<track> (Title).png' in the track folder. No subtitle style is needed; the build uses this card. Everything below can be changed and saved again.",
    "d.t_el": "Each row is a line on the card. Size fits the column by default; the song title should be the largest.",
    "d.t_thumb": "The card becomes the YouTube thumbnail. If something is unreadable at 160×90, make it larger or split it.",
    "d.t_save": "A 1920×1080 PNG saved as '<track> (Title).png' in the track folder (the old one goes to archive/); the style gets its path, duration and all card settings (title_card) so it can be redrawn later.",
    "d.end": "The card in the last seconds of the song (bar promo). Slavic tracks carry none.",
    "d.nomad": "Every Nomad style field as it is. Nomad's stock cards draw text themselves; our build uses finished images, so these stay for completeness.",
  },
};
/* a style from scratch: the default template, or a copy of any style without its song's card and effects */
Object.assign(DSTR.ru, { new_head: "Стиль трека", new_from: "основа", new_make: "Создать стиль",
  new_none: "У трека ещё нет своего стиля. Создайте его с нуля (по умолчанию) или копией любого стиля — титул, эффекты и минусовка прежнего трека не переносятся.",
  st_default: "★ по умолчанию (с нуля)", as_default: "★ Сделать стилем по умолчанию", as_default_q: "Новые треки будут начинаться с этого вида. Прежний стиль по умолчанию сохранится копией .bak. Продолжить?",
  as_default_ok: "теперь это стиль по умолчанию", reset_default: "Вернуть встроенный стиль по умолчанию", reset_default_q: "Стиль по умолчанию станет встроенным (белый по серому, Merriweather). Прежний сохранится копией .bak. Продолжить?",
  g_lead: "Индикатор ожидания", g_build: "Сборка",
  al_center: "по центру", al_left: "по левому краю" });
Object.assign(DSTR.en, { new_head: "Track style", new_from: "start from", new_make: "Create style",
  new_none: "This track has no style of its own yet. Create one from scratch (the default) or as a copy of any style — the old track's title card, effects and instrumental are not carried over.",
  st_default: "★ default (from scratch)", as_default: "★ Make this the default style", as_default_q: "New tracks will start with this look. The previous default is kept as a .bak copy. Go on?",
  as_default_ok: "this is now the default style", reset_default: "Restore the built-in default style", reset_default_q: "The default style goes back to the built-in one (white over grey, Merriweather). The previous one is kept as .bak. Go on?",
  g_lead: "Wait indicator", g_build: "Build",
  al_center: "centred", al_left: "left-aligned" });
Object.assign(DHELP.ru, {
  "d.new": "«По умолчанию» — нейтральный стиль с нуля: чёрный фон, спетое белое, неспетое серое, Merriweather, все настройки на месте. Копия другого стиля берёт его шрифт, цвета и раскладку, но не титул, не эффекты, не минусовку и не рецепты того трека. Свой стиль по умолчанию можно задать кнопкой «★» на вкладке «Оформление».",
  "d.lead": "Значок перед строкой, когда до пения долго (лид-ин). Порог — с какой паузы он появляется, с; размеры и сдвиг — в % кадра; прозрачность 0–100; обводка в px и её цвет «R, G, B». Цвет заливки — на вкладке «Цвета».",
  "d.align": "Выравнивание строк: по центру колонки или все строки от одного левого края.",
  "d.screen_gap": "Пауза между строками, с, после которой начинается новый экран.",
  "d.build": "Битрейт звука в готовом видео, кбит/с, и прожиг субтитров на видеокарте. Остальное для сборки — на вкладке «Сборка».",
  "d.word_gap": "Сколько пробелов между словами (целое: 1, 2, 3).",
});
Object.assign(DHELP.en, {
  "d.new": "Default is a neutral from-scratch style: black background, white sung over grey unsung, Merriweather, every setting present. A copy of another style takes its font, colours and layout but not that track's title card, effects, instrumental or recipes. Your own default can be set with the ★ button on the Design tab.",
  "d.lead": "The marker before a line when singing is a while off (lead-in). Threshold — the gap that brings it up, s; size and offset — % of the frame; opacity 0–100; outline in px and its colour \"R, G, B\". The fill colour is on the Colours tab.",
  "d.align": "Line alignment: centred in the column, or every line from one left edge.",
  "d.screen_gap": "The pause between lines, s, after which a new screen starts.",
  "d.build": "Audio bitrate of the finished video, kbit/s, and burning the subtitles on the GPU. The rest of the build lives on the Build tab.",
  "d.word_gap": "How many spaces between words (whole: 1, 2, 3).",
});
/* the style picker both tabs share: the default first, then every style file */
const styleLabel = s => s === "_default.json" ? dt("st_default") : s;
async function makeStyle(base, from) {
  const r = await api(`/api/tracks/${enc(base)}/style/new`, { method: "POST", body: { from } });
  delete DS[base];
  return r.style_path;
}

/* ---------- colour maths ---------- */
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const toRGB = v => {
  if (Array.isArray(v)) return v.slice(0, 3);
  const s = String(v ?? "").trim();
  if (s.startsWith("#")) return [1, 3, 5].map(i => parseInt(s.slice(i, i + 2), 16));
  const p = s.split(",").map(x => parseFloat(x));
  return p.length >= 3 && p.every(x => !isNaN(x)) ? p.slice(0, 3) : [0, 0, 0];
};
const alphaOf = v => { const p = String(v ?? "").split(","); return p.length > 3 ? parseFloat(p[3]) : 255; };
const hex = c => "#" + c.map(x => Math.round(clamp(x, 0, 255)).toString(16).padStart(2, "0")).join("");
const rgbStr = (c, a) => c.map(x => Math.round(x)).join(", ") + (a === undefined ? "" : `, ${a}`);
const lum = c => { const f = x => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; };
  const [r, g, b] = c.map(f); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
function toHSL([r, g, b]) {
  r /= 255; g /= 255; b /= 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2;
  if (mx === mn) return [0, 0, l];
  const d = mx - mn, s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
  const h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}
function fromHSL([h, s, l]) {
  const k = n => (n + h / 30) % 12, a = s * Math.min(l, 1 - l);
  const f = n => l - a * Math.max(-1, Math.min(k(n) - 3, 9 - k(n), 1));
  return [f(0), f(8), f(4)].map(x => x * 255);
}
const hueGap = (a, b) => { const d = Math.abs(a - b) % 360; return d > 180 ? 360 - d : d; };

/* the cover's main colours: k-means over the lit pixels (a black sleeve would otherwise
   hand back grey for everything), deterministic so "pick" gives the same answer twice */
/* onload rather than decode(): decode() waits for a painted frame and stalls in a hidden tab */
const loaded = img => img.complete && img.naturalWidth ? Promise.resolve(img)
  : new Promise((ok, bad) => { img.onload = () => ok(img); img.onerror = bad; });
async function coverColours(base) {
  const img = new Image();
  img.src = `/api/tracks/${enc(base)}/cover-image?t=${Date.now()}`;
  await loaded(img);
  const c = document.createElement("canvas"), n = 120;
  c.width = n; c.height = Math.max(1, Math.round(n * img.height / img.width));
  const g = c.getContext("2d");
  g.drawImage(img, 0, 0, c.width, c.height);
  const d = g.getImageData(0, 0, c.width, c.height).data, px = [];
  for (let i = 0; i < d.length; i += 4) if (Math.max(d[i], d[i + 1], d[i + 2]) > 40) px.push([d[i], d[i + 1], d[i + 2]]);
  if (!px.length) return { img, cl: [] };
  px.sort((a, b) => lum(a) - lum(b));
  const k = Math.min(8, px.length);
  let cen = Array.from({ length: k }, (_, i) => px[Math.floor((i + 0.5) * px.length / k)].slice());
  let lab = new Array(px.length).fill(0);
  for (let it = 0; it < 25; it++) {
    const sum = cen.map(() => [0, 0, 0, 0]);
    px.forEach((p, i) => {
      let best = 0, bd = Infinity;
      cen.forEach((q, j) => { const dd = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2; if (dd < bd) { bd = dd; best = j; } });
      lab[i] = best; const s = sum[best]; s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; s[3]++;
    });
    cen = cen.map((q, j) => sum[j][3] ? sum[j].slice(0, 3).map(x => x / sum[j][3]) : q);
  }
  const cnt = cen.map((_, j) => lab.filter(x => x === j).length);
  let cl = cen.map((c, j) => ({ c, share: cnt[j] / px.length, hsl: toHSL(c) })).filter(x => x.share > 0.01);
  // merge near-duplicates so a sleeve with one red does not offer it three times
  cl.sort((a, b) => b.share - a.share);
  const out = [];
  for (const x of cl) {
    const twin = out.find(y => hueGap(x.hsl[0], y.hsl[0]) < 12 && Math.abs(x.hsl[1] - y.hsl[1]) < 0.15 && Math.abs(x.hsl[2] - y.hsl[2]) < 0.15);
    if (twin) twin.share += x.share; else out.push(x);
  }
  out.forEach(x => x.score = x.hsl[1] * (0.35 + Math.sqrt(x.share)));
  return { img, cl: out.sort((a, b) => b.score - a.score) };
}

const LIGHTS = [0.96, 0.9, 0.82, 0.72, 0.62, 0.52, 0.42, 0.32, 0.22, 0.12];
/* rows of tones per cover colour, plus a row of tinted neutrals */
function swatchRows(cl) {
  // tones are rebuilt from hue and saturation, so colours differing only in lightness
  // would give the same row twice
  const uniq = [];
  for (const x of cl) if (!uniq.some(y => hueGap(x.hsl[0], y.hsl[0]) < 18 && Math.abs(x.hsl[1] - y.hsl[1]) < 0.25)) uniq.push(x);
  const rows = uniq.map(x => {
    const [h, s] = x.hsl;
    return { src: x.c, tones: LIGHTS.map(l => fromHSL([h, l > 0.85 ? Math.min(s, 0.55) : Math.max(s, 0.25), l])) };
  });
  const h0 = cl.length ? cl[0].hsl[0] : 0;
  rows.push({ src: null, tones: LIGHTS.map(l => fromHSL([h0, 0.08, l])) });
  return rows;
}

/* the lightest/darkest tone of hue h with saturation s that passes `min` against bg */
function toneFor(h, s, bg, min, prefer) {
  const ls = prefer === "dark" ? [...LIGHTS].reverse() : LIGHTS;
  let pick = null;
  for (const l of [...Array(60)].map((_, i) => prefer === "dark" ? 0.05 + i * 0.015 : 0.95 - i * 0.015)) {
    const c = fromHSL([h, s, l]);
    if (ratio(c, bg) >= min) pick = c; else if (pick) break;
  }
  return pick || fromHSL([h, s, ls[0]]);
}

/* ready-made combinations, best first */
function combos(cl, bg) {
  const out = [];
  const lightBg = lum(bg) > 0.4;
  for (const a of cl.filter(x => x.hsl[2] > 0.12).slice(0, 5)) {
    const [h, s0] = a.hsl, s = Math.max(s0, 0.3);
    const vivid = toneFor(h, Math.min(1, s * 1.1), bg, 3.2);          // unsung / accent
    const accent = toneFor(h, Math.min(1, s * 1.1), bg, 4.6);
    const bright = cl.reduce((m, x) => x.hsl[2] > m.hsl[2] && x !== a ? x : m, cl[0]);
    const tint = (hh, ss) => lightBg ? fromHSL([hh, Math.min(ss, 0.6), 0.2]) : fromHSL([hh, Math.min(ss, 0.5), 0.93]);
    const dark = fromHSL([h, Math.min(1, s), lightBg ? 0.85 : 0.1]);
    const base = { outline: dark, glow: fromHSL([h, Math.min(1, s), 0.6]), t_accent: accent };
    out.push({ name: "mono", sung: tint(h, s), unsung: vivid, ...base });
    if (bright && hueGap(bright.hsl[0], h) > 25) out.push({ name: "pair", sung: tint(bright.hsl[0], bright.hsl[1]), unsung: vivid, ...base });
    // the reverse: the colour lights up when sung, the waiting text is a quiet neutral
    out.push({ name: "lit", sung: toneFor(h, Math.min(1, s), bg, 7.2), unsung: fromHSL([h, 0.12, lightBg ? 0.6 : 0.42]), ...base,
      glow: toneFor(h, Math.min(1, s), bg, 5) });
  }
  out.forEach(c => { c.lead = c.sung; c.t_text = c.sung; });
  const fine = c => ratio(c.sung, bg) >= 7 && ratio(c.unsung, bg) >= 3 && ratio(c.sung, c.unsung) >= 1.6;
  const seen = new Set();
  return out.filter(c => { const k = hex(c.sung) + hex(c.unsung); if (seen.has(k)) return false; seen.add(k); return true; })
    .sort((x, y) => fine(y) - fine(x));
}

/* does colour c go with the others: same family, neighbour, opposite, or a neutral */
const chroma = c => (Math.max(...c) - Math.min(...c)) / 255;   // near-white and greys are neutral
function harmonious(c, others) {
  const [h] = toHSL(c);
  if (chroma(c) < 0.15) return true;
  return others.filter(o => chroma(o) >= 0.15).every(o => {
    const g = hueGap(h, toHSL(o)[0]);
    return g < 35 || (g > 150) || (g > 110 && g < 130);
  });
}

/* ---------- style access ---------- */
const K = () => DS[CUR].style.karaoke;
const B = () => (DS[CUR].style.build ||= {});
let CUR = null;
function touch() {
  DS[CUR].dirty = true;
  const m = $("#dsave-msg"); if (m) m.innerHTML = `<span class="warn">${dt("unsaved")}</span>`;
  schedulePreview();
}

/* ---------- font picker (each name drawn in its own face, like Youka) ---------- */
async function loadFonts() { if (!FONTS) FONTS = await api("/api/fonts"); return FONTS; }
const FACE_LOADS = {};
function faceOf(file) {
  if (FACES[file]) return FACES[file];
  const fam = "df_" + file.replace(/[^\w]/g, "_");
  FACES[file] = fam;
  const m = FONTS && FONTS.find(x => x.file === file);
  const f = new FontFace(fam, `url(/api/fonts/file?name=${enc(file)})`, m && m.wrange ? { weight: m.wrange.join(" ") } : {});
  FACE_LOADS[file] = f.load().then(x => document.fonts.add(x)).catch(() => {});
  return fam;
}
/* a weight inside a variable font travels with the file as "file|600"; a static file never asks for a
   weight, or the browser would fake a bold over it */
const fk = e => e.weight ? `${e.font}|${e.weight}` : e.font;
const wt = f => String(f).includes("|") ? String(f).split("|")[1] + " " : "";
const WEIGHT_NAMES = { ru: { 100: "Тонкий", 200: "Сверхсветлый", 300: "Светлый", 400: "Обычный", 500: "Средний", 600: "Полужирный", 700: "Жирный", 800: "Сверхжирный", 900: "Чёрный" },
  en: { 100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium", 600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black" } };
const wname = w => ((WEIGHT_NAMES[LANG] || WEIGHT_NAMES.ru)[Math.round(w / 100) * 100] || "") + ` ${w}`;
/* the canvas draws with whatever is loaded at that moment, so wait for the face itself */
async function faceReady(file) {
  const fam = faceOf(file);
  await FACE_LOADS[file];
  return fam;
}
/* a long title reads larger on two balanced lines than on one thin one */
function balance(text, keep = 14) {
  const w = text.split(/\s+/);
  if (text.length <= keep || w.length < 2) return text;
  let best = 1, diff = Infinity;
  for (let i = 1; i < w.length; i++) {
    const d = Math.abs(w.slice(0, i).join(" ").length - w.slice(i).join(" ").length);
    if (d < diff) { diff = d; best = i; }
  }
  return w.slice(0, best).join(" ") + "\n" + w.slice(best).join(" ");
}
/* one row per family; the weight is its own control beside the button. Files of one family at one weight
   (dup) stay hidden but still work where a style names them. vary: weights inside variable fonts too
   (the title canvas can draw them; libass subtitles cannot, so Design leaves it off). */
function fontButton(file, label, onPick, opt = {}) {
  let weight = opt.weight || 0;
  const wrap = document.createElement("span"); wrap.className = "fontwrap";
  const b = document.createElement("button");
  b.type = "button"; b.className = "fontbtn";
  const ws = document.createElement("select"); ws.className = "wsel"; ws.title = dt("weight");
  wrap.append(b, ws);
  const groupOf = (list, f) => list.filter(x => x.group === f.group);
  // the weights a family offers: its shown files, the current file even if hidden, inner weights when allowed
  const options = (list, g) => {
    const out = [];
    for (const m of groupOf(list, g)) {
      if (m.wrange && opt.vary) (m.inst && m.inst.length ? m.inst : [m.weight]).forEach(w => out.push({ f: m, w, v: true }));
      else if (!m.dup || m.file === file) out.push({ f: m, w: m.weight });
    }
    return out.sort((x, y) => x.w - y.w);
  };
  const curW = list => { const m = list.find(x => x.file === file); return weight || (m ? m.weight : 400); };
  const sync = list => {
    const m = list.find(x => x.file === file);
    if (!m) { b.textContent = label || file || dt("choose_font"); ws.hidden = true; if (file) b.style.fontFamily = `"${faceOf(file)}", system-ui`; return; }
    const ops = options(list, m), w = curW(list);
    b.textContent = m.group;
    b.style.fontFamily = `"${faceOf(file)}", system-ui`; b.style.fontWeight = weight ? String(weight) : "";
    ws.innerHTML = ops.map((o, i) => `<option value="${i}" ${o.f.file === file && (!o.v || o.w === w) ? "selected" : ""}>${wname(o.w)}</option>`).join("");
    ws.hidden = ops.length < 2;
    ws.onchange = () => { const o = ops[Number(ws.value)]; choose(o.f, o.v ? o.w : 0, list); };
  };
  const choose = (f, w, list) => { file = f.file; weight = w; sync(list); onPick(f, w || undefined); };
  // a family picked from the list keeps the thickness you had, as near as it goes
  const pickIn = (list, g, want, ok) => {
    const ops = options(list, g).filter(o => ok(o));
    const pool = ops.length ? ops : options(list, g);
    return pool.reduce((best, o) => Math.abs(o.w - want) < Math.abs(best.w - want) ? o : best);
  };
  b.textContent = label || file || dt("choose_font");
  if (file) b.style.fontFamily = `"${faceOf(file)}", system-ui`;
  ws.hidden = true;
  loadFonts().then(sync).catch(() => {});
  b.onclick = async () => {
    const list = await loadFonts();
    const pop = document.createElement("div");
    pop.className = "fontpop";
    pop.innerHTML = `<div class="row"><input type="search" placeholder="${dt("font_search")}" class="grow">
      <label class="btn small"><input type="checkbox" class="cyronly"> ${dt("cyr_only")}</label>
      <label class="btn small"><input type="checkbox" class="boldonly"> ${dt("bold_only")}</label>
      <label class="btn small">${dt("upload_font")}<input type="file" accept=".ttf,.otf,.ttc" hidden></label></div><div class="fl"></div>`;
    const fl = $(".fl", pop);
    const cur = list.find(x => x.file === file);
    // the family shown in its own default cut: the current file for the current family, else nearest to 400
    const families = () => {
      const by = new Map();
      for (const m of list) { if (!by.has(m.group)) by.set(m.group, []); by.get(m.group).push(m); }
      return [...by.values()].map(ms => {
        const shown = ms.filter(m => !m.dup);
        const face = cur && cur.group === ms[0].group ? cur : (shown.length ? shown : ms).reduce((x, y) => Math.abs(y.weight - 400) < Math.abs(x.weight - 400) ? y : x);
        const ws = [...new Set(shown.flatMap(m => m.wrange ? [m.wrange.join("–")] : [m.weight]))];
        return { group: ms[0].group, ms, face, ws, uses: ms.reduce((n, m) => n + m.uses, 0), files: ms.map(m => m.file).join(" "),
          cyr: ms.some(m => m.cyr), bold: ms.some(m => m.bold || m.wrange && m.wrange[1] >= 700), own: ms.some(m => m.own) };
      });
    };
    const row = F =>
        `<div class="fo ${cur && cur.group === F.group ? "on" : ""}" data-g="${esc(F.group)}"><span class="fn"><span data-face="${esc(F.face.file)}">${esc(F.group)}</span>${F.cyr ? `<span class="cyr" title="${dt("cyr")}">КРЛ</span>` : ""}${F.bold ? `<span class="cyr bold" title="${dt("bold")}">${dt("bold_tag")}</span>` : ""}</span>
          <span class="muted">${F.ws.length > 1 || String(F.ws[0]).includes("–") ? esc(F.ws.join(" · ")) : esc(wname(F.ws[0] || F.face.weight))}${F.own ? " · fonts/" : ""}${F.uses ? " · " + F.uses + "×" : ""}</span><span class="fs" data-face="${esc(F.face.file)}">${dt("sample")}</span></div>`;
    // the filters are remembered between visits
    let cyrOnly = false, boldOnly = false;
    try { cyrOnly = localStorage.getItem("dkm.font.cyronly") === "1"; boldOnly = localStorage.getItem("dkm.font.boldonly") === "1"; } catch (e) {}
    const okFile = o => (!cyrOnly || o.f.cyr) && (!boldOnly || (o.v ? o.w >= 600 : o.f.bold));
    const draw2 = q => {
      const pool = families().filter(F => (!cyrOnly || F.cyr) && (!boldOnly || F.bold));
      const hit = pool.filter(F => !q || (F.group + " " + F.files).toLowerCase().includes(q.toLowerCase()));
      // the ten most used go on top once more; the full list below stays alphabetical
      const top = q ? [] : pool.filter(F => F.uses).sort((a, b) => b.uses - a.uses || a.group.localeCompare(b.group)).slice(0, 10);
      fl.innerHTML = (top.length ? `<div class="fh">${dt("font_top")}</div>` + top.map(row).join("") + `<div class="fh">${dt("font_all")}</div>` : "")
        + hit.map(row).join("");
      const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.style.fontFamily = `"${faceOf(e.target.dataset.face)}"`; io.unobserve(e.target); } }), { root: fl });
      fl.querySelectorAll("[data-face]").forEach(el => io.observe(el));
      fl.querySelectorAll(".fo").forEach(el => el.onclick = () => {
        const F = pool.find(x => x.group === el.dataset.g);
        const o = pickIn(list, F.ms[0], cur ? curW(list) : 400, okFile);
        pop.remove(); choose(o.f, o.v ? o.w : 0, list);
      });
    };
    $("input[type=search]", pop).oninput = e => draw2(e.target.value);
    const co = $(".cyronly", pop); co.checked = cyrOnly;
    co.onchange = () => { cyrOnly = co.checked; try { localStorage.setItem("dkm.font.cyronly", cyrOnly ? "1" : ""); } catch (e) {} draw2($("input[type=search]", pop).value); };
    const bo = $(".boldonly", pop); bo.checked = boldOnly;
    bo.onchange = () => { boldOnly = bo.checked; try { localStorage.setItem("dkm.font.boldonly", boldOnly ? "1" : ""); } catch (e) {} draw2($("input[type=search]", pop).value); };
    $("input[type=file]", pop).onchange = async e => {
      const fd = new FormData(); fd.append("font", e.target.files[0]);
      try { const f = await api("/api/fonts", { method: "POST", body: fd }); list.unshift(f); draw2(""); }
      catch (err) { alert(err.message); }
    };
    document.querySelectorAll(".fontpop").forEach(x => x.remove());
    wrap.after(pop);
    draw2("");
    $("input[type=search]", pop).focus();
    setTimeout(() => document.addEventListener("click", function off(ev) {
      if (!pop.contains(ev.target) && ev.target !== b) { pop.remove(); document.removeEventListener("click", off); }
    }), 0);
  };
  return wrap;
}
const fileOfPath = p => String(p || "").split("/").pop();

/* ---------- generic field binding ---------- */
function bindField(el, get, set, type) {
  const v = get();
  if (type === "bool") el.checked = !!v; else el.value = v ?? "";
  el.addEventListener(type === "bool" ? "change" : "input", () => {
    let x = type === "bool" ? el.checked : el.value;
    if (type === "num") x = x === "" ? null : Number(x);
    set(x); touch();
  });
}
/* conventional names first, the style key beside them so the file stays readable */
const LBL = {
  ru: { font_size: "кегль", text_case_transform: "регистр", bold: "жирный", italic: "курсив", underline: "подчёркнутый",
    strike_out: "зачёркнутый", spacing: "межбуквенный", scale_x: "ширина букв, %", scale_y: "высота букв, %", angle: "поворот",
    border_style: "вид края", outline: "обводка", shadow: "тень", text_center_x: "центр по X", text_center_y: "центр по Y",
    text_max_width: "макс. ширина строки", max_line_length: "макс. символов в строке", max_visible_lines: "строк на экране",
    top_padding: "отступ сверху", line_spacing: "межстрочный", margin_l: "поле слева", margin_r: "поле справа", margin_v: "поле по вертикали",
    word_gap: "пробел между словами", fade_in_ms: "появление, мс", fade_out_ms: "исчезание, мс", post_roll_time: "задержка страницы, с",
    pixel_indicators: "пиксельные индикаторы", background_color: "цвет фона", background_image: "картинка фона",
    ass_name: "имя стиля", encoding: "кодировка", glow_sigma: "размытие свечения", glow_gain: "яркость свечения" },
  en: { font_size: "size", text_case_transform: "case", bold: "bold", italic: "italic", underline: "underline", strike_out: "strike-out",
    spacing: "letter spacing", scale_x: "letter width, %", scale_y: "letter height, %", angle: "rotation", border_style: "edge type",
    outline: "outline", shadow: "shadow", text_center_x: "centre X", text_center_y: "centre Y", text_max_width: "max line width",
    max_line_length: "max characters per line", max_visible_lines: "lines on screen", top_padding: "top padding", line_spacing: "line spacing",
    margin_l: "left margin", margin_r: "right margin", margin_v: "vertical margin", word_gap: "word gap", fade_in_ms: "fade in, ms",
    fade_out_ms: "fade out, ms", post_roll_time: "page hold, s", pixel_indicators: "pixel indicators", background_color: "background colour",
    background_image: "background image", ass_name: "style name", encoding: "encoding", glow_sigma: "glow blur", glow_gain: "glow brightness" },
};
Object.assign(LBL.ru, { text_align: "выравнивание", screen_gap_threshold: "новый экран после паузы, с",
  lead_in_enabled: "показывать индикатор", lead_in_gap_threshold: "с какой паузы, с", lead_in_width_percent: "ширина, % кадра",
  lead_in_height_percent: "высота, % кадра", lead_in_opacity_percent: "непрозрачность, %", lead_in_outline_thickness: "обводка, px",
  lead_in_outline_color: "цвет обводки", lead_in_horiz_offset_percent: "сдвиг по X, %", lead_in_vert_offset_percent: "сдвиг по Y, %",
  audio_kbps: "звук, кбит/с", gpu_burn: "прожиг на видеокарте", scroll_above: "прокрутка: спетых строк над активной", active_scale: "прокрутка: увеличение активной строки", sung_blur: "спетое: размытие", sung_dim: "спетое: приглушить, %" });
Object.assign(LBL.en, { text_align: "alignment", screen_gap_threshold: "new screen after a gap, s",
  lead_in_enabled: "show the indicator", lead_in_gap_threshold: "from a gap of, s", lead_in_width_percent: "width, % of frame",
  lead_in_height_percent: "height, % of frame", lead_in_opacity_percent: "opacity, %", lead_in_outline_thickness: "outline, px",
  lead_in_outline_color: "outline colour", lead_in_horiz_offset_percent: "X offset, %", lead_in_vert_offset_percent: "Y offset, %",
  audio_kbps: "audio, kbit/s", gpu_burn: "burn on the GPU", scroll_above: "scrolling: sung lines above the active one", active_scale: "scrolling: active line scale", sung_blur: "sung: blur", sung_dim: "sung: dim, %" });
const lbl = k => `<span title="${k}">${esc((LBL[LANG] || LBL.ru)[k] || k)}</span>`;

/* fields described as [key, label, help, type, extra] bound to obj */
function fieldsHTML(rows, a = "data-k") {
  return rows.map(([k, , help, type, ex]) => field(lbl(k), help,
    type === "bool" ? `<input type="checkbox" ${a}="${k}">`
      : type === "select" ? `<select ${a}="${k}">${ex.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("")}</select>`
        : `<input ${a}="${k}" ${type === "num" ? `type="number" step="${ex || 1}"` : ""} style="max-width:${type === "num" ? 120 : 420}px">`)).join("");
}
function bindRows(root, rows, obj, a = "data-k") {
  rows.forEach(([k, , , type]) => {
    const el = root.querySelector(`[${a}="${k}"]`);
    if (el) bindField(el, () => obj()[k], v => { obj()[k] = v; }, type === "bool" ? "bool" : type === "num" ? "num" : "text");
  });
}

/* ---------- the Subtitles tab: the look and the run in one place ---------- */
// No style has to be picked first: a track without one opens on the default, and its own copy is
// written by the first save or by Create subtitles. Another style's look is an optional import.
Object.assign(DSTR.ru, { save: "Сохранить", look: "Вид", look_new: "по умолчанию — своя копия появится при сохранении",
  look_from: "взять вид из другого стиля…", look_replace_q: "Заменить шрифт, цвета и раскладку видом «{0}»? Несохранённые правки пропадут.",
  g_char: "Шрифт и текст", g_anim: "Анимация и индикатор ожидания", edge_outline: "обводка", edge_box: "плашка", border_style: "край букв",
  subs_stale: "Вид менялся после субтитров — нажмите «Создать субтитры», иначе видео соберётся по-старому." });
Object.assign(DSTR.en, { save: "Save", look: "Look", look_new: "default — the track's own copy is written on save",
  look_from: "take the look of another style…", look_replace_q: "Replace font, colours and layout with the look of \"{0}\"? Unsaved changes are lost.",
  g_char: "Font and text", g_anim: "Animation and wait indicator", edge_outline: "outline", edge_box: "box", border_style: "letter edge",
  subs_stale: "The look changed after the subtitles were made — press Create subtitles, or the video keeps the old look." });

// the subtitle type, the first choice on the tab (KARAOKE_LAYOUT)
const LAYOUTS = [["page", "▤"], ["scroll", "⇡"], ["line", "⇅"]];
Object.assign(DSTR.ru, { ly_page: "Постраничный", ly_page_d: "страница строк целиком, потом следующая",
  ly_scroll: "Прокрутка", ly_scroll_d: "строки едут снизу вверх",
  ly_line: "Построчный", ly_line_d: "новая строка появляется, пока поётся предыдущая" });
Object.assign(DSTR.en, { ly_page: "Page mode", ly_page_d: "a page of lines at once, then the next",
  ly_scroll: "Scrolling", ly_scroll_d: "lines run from the bottom up",
  ly_line: "Line-by-line", ly_line_d: "the next line appears while the current one is sung" });
Object.assign(DHELP.ru, {
  "d.layout": "Как строки появляются и уходят. Постраничный — страница (разбивка ниже, в «Страницах») появляется целиком и уходит целиком, когда начинается следующая. Прокрутка — видно «строк на экране» (раскладка), над поющейся остаётся одна спетая; перед новой строкой всё плавно сдвигается вверх, новая въезжает снизу. Построчный — две строки: спетая сменяется следующей, пока поётся соседняя, следующая видна минимум за секунду до пения. Во всех трёх проигрыши и индикаторы ожидания работают одинаково.",
  "d.pages_only": "Только для постраничного режима: сколько строк на каждой странице.",
  "d.sung": "Строки, кроме активной, отходят на второй план: размытие (радиус, 0 — нет) и приглушение (%, 0 — нет). В прокрутке — по расстоянию от активной строки, сверху и снизу: соседние почти чёткие, с третьей — полная сила; меняется вместе со сдвигом строки, без задержки. В постраничном и построчном — спетая строка, через 0.15 с после последнего слова. При размытии обводка убирается." });
Object.assign(DHELP.en, {
  "d.layout": "How lines come and go. Page mode: a page (split below, under Pages) appears whole and leaves whole when the next one starts. Scrolling: \"lines on screen\" (Layout) are visible, one sung line stays above the one being sung; before a new line everything glides up and the new one enters from below. Line-by-line: two rows; a sung line is replaced by the next while its neighbour is sung, the next one visible at least a second before it is sung. Instrumental breaks and wait indicators work the same in all three.",
  "d.pages_only": "Page mode only: how many lines go on each page.",
  "d.sung": "Lines other than the active one step back: blur (radius, 0 = off) and dim (%, 0 = off). Scrolling: by distance from the active line, above and below — neighbours nearly sharp, full strength from the third — changing with the line's move, no delay. Page and line-by-line: the sung line, 0.15 s after its last word. The outline goes when a line blurs." });

async function saveStyle(base, S) {
  const r = await api(`/api/tracks/${enc(base)}/design`, { method: "POST", body: { style: S.style } });
  S.dirty = false; S.style_path = r.style_path; S.shared_with = []; S.subs_stale = true; T.style = r.style_path;
  return r.style_path;
}
// old links to the Design tab land on Subtitles
PANES.design = (p, base) => { location.hash = `#/t/${enc(base)}/subs`; };
PANES.subs = async function (p, base) {
  Object.assign(HELP, DHELP[LANG] || DHELP.ru);
  CUR = base;
  const S = await designState(base);
  const env = Object.assign({}, (T.state && T.state.subs_env) || T.last_build_env || {});
  // timed syllables -> syllable highlight by default (rule of 26.10.2026)
  if (!env.KARAOKE_HIGHLIGHT && T.has_syllables) env.KARAOKE_HIGHLIGHT = "syllable";
  const R = subRows();
  const layout = ["page", "scroll", "line"].includes(env.KARAOKE_LAYOUT) ? env.KARAOKE_LAYOUT : "page";
  const others =T.styles.filter(s => `styles/${s}` !== S.style_path);
  p.innerHTML = `<div class="row subhead"><h2 class="grow">${t("sb_title")} ${info("step.subs")}</h2>
      <span id="dsave-msg">${S.dirty ? `<span class="warn">${dt("unsaved")}</span>` : ""}</span>
      <button type="button" id="dsave">${dt("save")}</button>
      <button class="primary" type="button" id="go" ${T.stages.aligned ? "" : "disabled"}>${t("make_subs")}</button></div>
    ${T.stages.aligned ? "" : blockedBox([{ code: "no_timings", go: "align" }], base)}
    ${S.subs_stale ? `<div class="hint"><span>${dt("subs_stale")}</span></div>` : ""}
    <div class="layouts" id="lay"><input type="hidden" name="layout" value="${esc(layout)}">
      ${LAYOUTS.map(([v, icon]) => `<button type="button" class="lay ${v === layout ? "on" : ""}" data-v="${v}">
        <span class="lic">${icon}</span><b>${dt("ly_" + v)}</b><span class="muted">${dt("ly_" + v + "_d")}</span></button>`).join("")}
      ${info("d.layout")}</div>
    <div class="row lookline muted">${dt("look")}: <b>${esc(S.style_path || dt("look_new"))}</b>${info("d.new")}
      ${S.shared_with.length ? `<span class="warn">${dt("shared", S.shared_with.length)}</span>` : ""}
      <select id="lfrom"><option value="">${dt("look_from")}</option>${others.map(s => `<option value="${esc(s)}">${esc(styleLabel(s))}</option>`).join("")}</select>
      <button class="small" type="button" id="ddef" title="${esc(dt("as_default_q"))}">${dt("as_default")}</button></div>
    ${previewBox(S)}
    <div id="sg" class="tdense">
      ${group(dt("g_char"), "d.font", `<div id="charp" class="span"></div>`, true)}
      ${group(dt("s_colors"), "d.auto", `<div id="colp" class="span"></div>`, true)}
      ${group(dt("g_layout"), null, fieldsHTML(R.layout))}
      ${group(t("g_highlight"), null, `
        ${field("KARAOKE_HIGHLIGHT", "f.highlight", `<select name="highlight">${opt("syllable", env.KARAOKE_HIGHLIGHT, t("hl_syllable"))}${opt("word", env.KARAOKE_HIGHLIGHT || "word", t("hl_word"))}${opt("line", env.KARAOKE_HIGHLIGHT, t("hl_line"))}</select>`)}
        ${field("KARAOKE_FILL", "f.fill", `<select name="fill">${opt("wipe", env.KARAOKE_FILL || "wipe", t("fl_wipe"))}${opt("instant", env.KARAOKE_FILL, t("fl_instant"))}</select>`)}`)}
      ${group(t("g_pages"), "d.pages_only", `
        ${field("KARAOKE_PAGE_GROUPS", "f.page_groups", `<input name="page_groups" placeholder="${t("ph_groups")}" data-label="${t("lb_pages")}">`)}
        ${field("KARAOKE_FORCE_INSTRUMENTAL", "f.force_instrumental", `<input name="force_instrumental" value="${esc(env.KARAOKE_FORCE_INSTRUMENTAL || T.suggest_force_instrumental)}" placeholder="0-67.2" data-label="${t("lb_intro")}">`)}
        ${field("KARAOKE_VOCALS_FOR_SECTIONS", "f.vocals_for_sections", `<input name="vocals_for_sections" value="${esc(env.KARAOKE_VOCALS_FOR_SECTIONS || "")}">`)}
        ${field("KARAOKE_ENDCARD_FADE", "f.endcard_fade", `<input name="endcard_fade" value="${esc(env.KARAOKE_ENDCARD_FADE || "")}" data-label="fade">`)}`)}
      ${group(dt("g_anim"), "d.lead", fieldsHTML(R.anim) + fieldsHTML(R.lead))}
      ${group(dt("g_glow"), "d.glow", fieldsHTML(R.glow, "data-b"))}
      ${group(dt("s_end"), "d.end", `<div id="endp" class="span"></div>`)}
      ${group(t("g_more"), null, `
        ${field(t("f_res"), "f.resolution", `<select name="resolution">${opt("1920x1080", "1920x1080", "1920x1080")}${opt("1280x720", "", "1280x720")}</select>`)}
        ${field(t("f_voices"), "f.voices", `<input type="checkbox" name="voices" data-on="${t("on_voices")}">`)}
        ${field(t("f_marks"), "f.marks", `<select name="marks"><option value="">${t("no_underline")}</option>${T.marks.map(m => opt(m, "", m)).join("")}</select>`)}
        ${field(t("f_trim"), "f.trim_after", `<input name="trim_after" value="${T.last_end ? (T.last_end + 0.5).toFixed(2) : ""}" data-label="${t("lb_tail")}">`)}
        ${fieldsHTML(R.bg)}${fieldsHTML(R.build, "data-b")}${fieldsHTML(R.tech)}`)}
      ${group(dt("s_all"), "d.nomad", `<div id="allp" class="span"></div>`)}
    </div>`;
  const sg = $("#sg");
  // the page plan only means something in page mode
  const pagesGroup = $('[name="page_groups"]', sg).closest("details");
  const showLayout = v => {
    $('[name="layout"]', p).value = v;
    p.querySelectorAll(".lay").forEach(b => b.classList.toggle("on", b.dataset.v === v));
    pagesGroup.hidden = v !== "page";
  };
  p.querySelectorAll(".lay").forEach(b => b.onclick = () => showLayout(b.dataset.v));
  showLayout(layout);
  charSubs($("#charp"));
  for (const k of ["layout", "anim", "lead", "bg", "tech"]) bindRows(sg, R[k], K);
  bindRows(sg, R.glow, B, "data-b"); bindRows(sg, R.build, B, "data-b");
  await subColors($("#colp"), base, S);
  await subEnd($("#endp"), base, S);
  await subAll($("#allp"), base, S);
  liveSummary(sg);
  wirePreview(S);
  $("#dsave").onclick = async () => {
    try { const rel = await saveStyle(base, S); $("#dsave-msg").innerHTML = `<span class="ok">${dt("saved")} → ${esc(rel)}</span>`; }
    catch (e) { $("#dsave-msg").innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
  };
  // the look on screen is what goes into the subtitles: saved first when it has to be
  $("#go").onclick = async () => {
    try {
      if (S.dirty || !S.style_path) await saveStyle(base, S);
      const prm = collect(sg); prm.style = S.style_path; prm.layout = $('[name="layout"]', p).value; S.subs_stale = false;
      run(base, "subs", prm);
    } catch (e) { $("#dsave-msg").innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
  };
  // another style's text look; this track's title card, end card and build stay as they are
  $("#lfrom").onchange = async e => {
    const name = e.target.value;
    if (!name || !confirm(dt("look_replace_q", styleLabel(name)))) { e.target.value = ""; return; }
    try {
      const tpl = await api(`/api/styles/template?rel=${enc(name)}`);
      S.style.karaoke = tpl.karaoke;
      for (const k of ["glow_sigma", "glow_gain", "glow_colour"]) { if (tpl.build && k in tpl.build) B()[k] = tpl.build[k]; else delete B()[k]; }
      S.combo = 0; touch(); PANES.subs(p, base);
    } catch (err) { $("#dsave-msg").innerHTML = `<span class="bad">${esc(err.message)}</span>`; }
  };
  $("#ddef").onclick = async () => {
    if (!confirm(dt("as_default_q"))) return;
    try {
      await api("/api/styles/default", { method: "POST", body: { style: S.style } });
      $("#dsave-msg").innerHTML = `<span class="ok">${dt("as_default_ok")}</span>`;
    } catch (e) { $("#dsave-msg").innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
  };
};

/* ---------- the Title tab ---------- */
async function designState(base) {
  if (!DS[base]) {
    const d = await api(`/api/tracks/${enc(base)}/design`);
    DS[base] = { ...d, dirty: false, sub: "text", combo: 0, bg: "black", lines: 3 };
  }
  return DS[base];
}
PANES.title = async function (p, base) {
  Object.assign(HELP, DHELP[LANG] || DHELP.ru);
  CUR = base;
  const S = await designState(base);
  if (S.cover && !S.pal) { try { S.pal = await coverColours(base); } catch (e) { S.pal = { cl: [] }; } }
  // nothing made yet: generate and keep it at once, the track is ready for the build
  // a card the style already names (assets/, older tracks) counts as made by hand: never replaced unasked
  const styled = S.style && S.style.intro && S.style.intro.existing_image;
  const auto = !S.title_card && !S.has_title && !styled && !(S.style && S.style.title_card && S.style.title_card.artist);
  const handMade = !S.title_card && (S.has_title || !!styled);
  p.innerHTML = `<div class="row"><h2 class="grow">${dt("tt_head")} ${info("d.tt_tab")}</h2></div>
    ${handMade ? `<div class="hint"><span>${dt("tt_handmade")}</span></div>` : ""}
    ${S.cover ? "" : `<p class="warn">${dt("tt_no_cover")}</p>`}
    <div id="tbody"></div>`;
  await subTitle($("#tbody"), base, S, auto);
};

/* the libass frame, redrawn a moment after the last change */
let prevTimer = null, prevSeq = 0;
function previewBox(S) {
  return `<div class="dprev"><div class="row"><b>${dt("preview")}</b>${info("d.preview")}
      <label class="row muted">${dt("bg")}<select id="pbg">
        <option value="black">${dt("bg_black")}</option>${S.cover ? `<option value="cover">${dt("bg_cover")}</option>` : ""}
        <option value="style">${dt("bg_style")}</option></select></label>
      <label class="row muted">${dt("lines")}<select id="pln">${[2, 3, 4, 5].map(n => `<option>${n}</option>`).join("")}</select></label>
      <button class="small" type="button" id="prf">${dt("refresh")}</button><span class="muted" id="pst"></span></div>
    <img id="pimg" alt=""></div>`;
}
function wirePreview(S) {
  $("#pbg").value = S.bg; $("#pln").value = S.lines;
  $("#pbg").onchange = e => { S.bg = e.target.value; schedulePreview(0); };
  $("#pln").onchange = e => { S.lines = +e.target.value; schedulePreview(0); };
  $("#prf").onclick = () => schedulePreview(0);
  schedulePreview(0);
}
function schedulePreview(delay = 450) {
  if (!$("#pimg")) return;
  clearTimeout(prevTimer);
  prevTimer = setTimeout(async () => {
    const S = DS[CUR], seq = ++prevSeq;
    $("#pst").textContent = dt("rendering");
    const bg = S.bg === "style" ? (K().background_color || "#000000") : S.bg;
    try {
      const r = await fetch(`/api/tracks/${enc(CUR)}/preview`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ karaoke: K(), build: B(), bg, lines: S.lines }) });
      if (!r.ok) throw new Error((await r.json()).detail);
      const url = URL.createObjectURL(await r.blob());
      if (seq !== prevSeq || !$("#pimg")) return;
      $("#pimg").src = url; $("#pst").textContent = "";
    } catch (e) { if ($("#pst")) $("#pst").innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
  }, delay);
}

/* ---------- a character panel in the manner of Photoshop's: icons, small numbers, toggles ----------
   Every number can be typed or dragged: hold the icon and move left or right. The full name is the
   tooltip. One builder serves the subtitles (data-k) and every text block of the title card (data-t). */
const cnum = (attr, k, icon, tip, step = 1, extra = "") =>
  `<label class="cn" title="${esc(tip)}"><span class="ci">${icon}</span><input type="number" ${attr}="${k}" data-num step="${step}" ${extra}></label>`;
const ccol = (attr, k, tip) => `<label class="cn cc" title="${esc(tip)}"><input type="color" ${attr}="${k}"></label>`;
const ctog = (attr, k, glyph, tip, css = "") =>
  `<label class="ct" title="${esc(tip)}"><input type="checkbox" ${attr}="${k}"><span style="${css}">${glyph}</span></label>`;
const cseg = (attr, k, opts, tip, extra = "") =>
  `<span class="cseg" title="${esc(tip)}"><select ${attr}="${k}" ${extra} hidden>${opts.map(([v]) => `<option value="${esc(v)}">${esc(v)}</option>`).join("")}</select>`
  + opts.map(([v, g, tt]) => `<button type="button" data-v="${esc(v)}" title="${esc(tt)}">${g}</button>`).join("") + `</span>`;
function wireChar(root) {
  root.querySelectorAll(".cseg").forEach(sg => {
    const sel = $("select", sg);
    const sync = () => sg.querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.v === sel.value));
    sg.querySelectorAll("button").forEach(b => b.onclick = () => {
      sel.value = b.dataset.v;
      sel.dispatchEvent(new Event("input", { bubbles: true })); sel.dispatchEvent(new Event("change", { bubbles: true }));
      sync();
    });
    sync();
  });
  root.querySelectorAll(".cn .ci").forEach(ic => {
    const inp = ic.parentElement.querySelector("input[type=number]");
    if (!inp) return;
    ic.onpointerdown = e => {
      e.preventDefault(); ic.setPointerCapture(e.pointerId);
      const x0 = e.clientX, v0 = Number(inp.value) || 0, st = Number(inp.step) || 1;
      ic.onpointermove = m => {
        let v = v0 + Math.round((m.clientX - x0) / 4) * st;
        if (inp.min !== "") v = Math.max(Number(inp.min), v);
        if (inp.max !== "") v = Math.min(Number(inp.max), v);
        v = Number(v.toFixed(3));
        if (String(v) !== inp.value) { inp.value = v; inp.dispatchEvent(new Event("input", { bubbles: true })); }
      };
      ic.onpointerup = () => { ic.onpointermove = null; };
    };
  });
}
const CASE_SUBS = () => [["none", "Ab", dt("c_keep")], ["uppercase", "AB", dt("c_upper")], ["lowercase", "ab", dt("c_lower")]];
const CASE_TITLE = () => [["upper", "AB", dt("c_upper")], ["title", "Ab", dt("c_title")], ["lower", "ab", dt("c_lower")], ["keep", "A?", dt("c_keep")]];

/* the song text: font row, numbers, toggles */
function charSubs(box) {
  const L = k => (LBL[LANG] || LBL.ru)[k] || k, a = "data-k", k = K();
  box.innerHTML = `<div class="charp">
    <div class="cfont"><span id="fpick"></span></div>
    <div class="cgrid">
      ${cnum(a, "font_size", "tT", L("font_size"), 1, 'min="1"')}${cnum(a, "line_spacing", "A≡", L("line_spacing"))}
      ${cnum(a, "spacing", "VA", L("spacing"), 0.5)}${cnum(a, "angle", "↻", L("angle"), 0.5)}
      ${cnum(a, "scale_y", "↕T", L("scale_y"), 1, 'min="1"')}${cnum(a, "scale_x", "T↔", L("scale_x"), 1, 'min="1"')}
      ${cnum(a, "outline", "◯", L("outline"), 0.5, 'min="0"')}${cnum(a, "shadow", "◪", L("shadow"), 0.5, 'min="0"')}
    </div>
    <div class="ctogs">${ctog(a, "bold", "B", L("bold"), "font-weight:800")}${ctog(a, "italic", "I", L("italic"), "font-style:italic;font-family:serif")}${ctog(a, "underline", "U", L("underline"), "text-decoration:underline")}${ctog(a, "strike_out", "S", L("strike_out"), "text-decoration:line-through")}
      <i class="csep"></i>${cseg(a, "text_case_transform", CASE_SUBS(), L("text_case_transform"))}
      <i class="csep"></i>${cseg(a, "border_style", [["1", dt("edge_outline"), dt("edge_outline")], ["3", dt("edge_box"), dt("edge_box")]], dt("border_style"), "data-num")}</div>
  </div>`;
  box.querySelectorAll(`[${a}]`).forEach(el => {
    const key = el.getAttribute(a);
    bindField(el, () => K()[key], v => { K()[key] = v; }, el.type === "checkbox" ? "bool" : "num" in el.dataset ? "num" : "text");
  });
  if (k.border_style == null) box.querySelector('[data-k="border_style"]').value = "1";
  wireChar(box);
  $("#fpick").appendChild(fontButton(fileOfPath(k.font_path), k.font, f => {
    K().font = f.family; K().font_path = f.path; touch();
  }));
}

/* the subtitle settings that are not in the character panel, as [key, label, help, type, extra] */
function subRows() {
  return {
    layout: [["text_center_x", "", "d.center", "num"], ["text_center_y", "", "d.center", "num"],
      ["text_max_width", "", "d.max_width", "num"], ["max_line_length", "", "d.max_line_length", "num"],
      ["max_visible_lines", "", "d.max_visible_lines", "num"], ["top_padding", "", "d.top_padding", "num"],
      ["word_gap", "", "d.word_gap", "num", 1], ["text_align", "", "d.align", "select", [["center", dt("al_center")], ["left", dt("al_left")]]],
      ["margin_l", "", "d.margins", "num"], ["margin_r", "", "d.margins", "num"], ["margin_v", "", "d.margins", "num"]],
    anim: [["fade_in_ms", "", "d.fade", "num"], ["fade_out_ms", "", "d.fade", "num"],
      ["post_roll_time", "", "d.post_roll", "num", 0.1], ["screen_gap_threshold", "", "d.screen_gap", "num", 0.5],
      ["pixel_indicators", "", "d.pixel", "bool"], ["scroll_above", "", "d.sung", "num", 1], ["active_scale", "", "d.sung", "num", 0.1], ["sung_blur", "", "d.sung", "num", 0.5], ["sung_dim", "", "d.sung", "num", 5]],
    lead: [["lead_in_enabled", "", "d.lead", "bool"], ["lead_in_gap_threshold", "", "d.lead", "num", 0.5],
      ["lead_in_width_percent", "", "d.lead", "num", 0.1], ["lead_in_height_percent", "", "d.lead", "num", 0.1],
      ["lead_in_opacity_percent", "", "d.lead", "num", 1], ["lead_in_outline_thickness", "", "d.lead", "num", 1],
      ["lead_in_outline_color", "", "d.lead", "text"], ["lead_in_horiz_offset_percent", "", "d.lead", "num", 0.1],
      ["lead_in_vert_offset_percent", "", "d.lead", "num", 0.1]],
    glow: [["glow_sigma", "", "d.glow", "num", 0.5], ["glow_gain", "", "d.glow", "num", 0.05]],
    build: [["audio_kbps", "", "d.build", "num", 32], ["gpu_burn", "", "d.build", "bool"]],
    bg: [["background_color", "", "d.bg", "text"], ["background_image", "", "d.bg", "text"]],
    tech: [["ass_name", "", "d.tech", "text"], ["encoding", "", "d.tech", "num"]],
  };
}

/* ---------- Colours ---------- */
const SLOTS = () => {
  const k = K(), b = B();
  return [
    ["sung", "slot_sung", () => k.primary_color, v => setMain("primary_color", v)],
    ["unsung", "slot_unsung", () => k.secondary_color, v => setMain("secondary_color", v)],
    ["outline", "slot_outline", () => k.outline_color, v => setMain("outline_color", v)],
    ["lead", "slot_lead", () => k.lead_in_color || k.primary_color, v => { k.lead_in_color = rgbStr(toRGB(v)); }],
    ["glow", "slot_glow", () => b.glow_colour || k.primary_color, v => { b.glow_colour = rgbStr(toRGB(v)).replace(/ /g, ""); }],
    ["back", "slot_back", () => k.back_color, v => { k.back_color = rgbStr(toRGB(v), alphaOf(k.back_color)); }],
  ];
};
/* main colours; voice 1 follows when it was the same colour before */
function setMain(key, v) {
  const k = K(), old = k[key];
  const nv = rgbStr(toRGB(v), alphaOf(old) || 255);
  for (const s of Object.values(k.singers || {})) if (s[key] && hex(toRGB(s[key])) === hex(toRGB(old))) s[key] = nv;
  k[key] = nv;
}
function bgColour() { return toRGB(K().background_color || "#000000"); }

async function subColors(body, base, S) {
  const k = K();
  body.innerHTML = `
    <div class="row" style="margin:4px 0 8px">${S.cover ? `<img id="cimg" class="cthumb" alt="">` : `<span class="warn">${dt("no_cover")}</span>`}
      <button class="primary" type="button" id="cauto" ${S.cover ? "" : "disabled"}>${dt("auto")}</button>
      <button type="button" id="cnext" ${S.cover ? "" : "disabled"}>⟳ ${dt("other")}</button>${info("d.auto")}</div>
    <div id="ccombos"></div>
    <div id="cwarn"></div>
    <h2 style="margin-top:12px">${dt("g_song")} ${info("d.slots")}</h2><div class="slots" id="cs"></div>
    ${k.singers ? group(dt("g_singers"), "d.singers", `<div id="csing" class="slots"></div>`) : ""}
    ${S.style.chorus ? group(dt("g_chorus"), "d.chorus", `<div id="cch" class="slots"></div>`) : ""}`;
  if (S.cover && !S.pal) {
    try { S.pal = await coverColours(base); } catch (e) { S.pal = { cl: [] }; }
  }
  if (S.cover && S.pal && S.pal.img) $("#cimg").src = S.pal.img.src;
  const rows = S.pal ? swatchRows(S.pal.cl) : [];
  const bg = bgColour();
  const list = S.pal ? combos(S.pal.cl, bg) : [];
  const apply = c => {
    setMain("primary_color", c.sung); setMain("secondary_color", c.unsung); setMain("outline_color", c.outline);
    K().lead_in_color = rgbStr(c.lead); B().glow_colour && (B().glow_colour = rgbStr(c.glow).replace(/ /g, ""));
    touch(); drawSlots(); drawCombos();
  };
  const drawCombos = () => {
    $("#ccombos").innerHTML = list.length ? `<div class="muted" style="margin-bottom:4px">${dt("combos")}</div><div class="combos">${list.map((c, i) =>
      `<button type="button" class="combo ${i === S.combo ? "on" : ""}" data-i="${i}" style="background:${hex(bg)}">
        <b style="color:${hex(c.sung)}">Aa</b><b style="color:${hex(c.unsung)}">Aa</b><i style="background:${hex(c.t_accent)}"></i></button>`).join("")}</div>` : "";
    $("#ccombos").querySelectorAll(".combo").forEach(b => b.onclick = () => { S.combo = +b.dataset.i; apply(list[S.combo]); });
  };
  $("#cauto").onclick = () => { S.combo = 0; if (list[0]) apply(list[0]); };
  $("#cnext").onclick = () => { if (!list.length) return; S.combo = (S.combo + 1) % list.length; apply(list[S.combo]); };

  const singerSlots = Object.entries(k.singers || {}).flatMap(([n, s]) => ["primary_color", "secondary_color", "outline_color"].map(f =>
    [`s${n}${f}`, `${n === "both" ? "1+2" : n}: ${f.replace("_color", "")}`, () => s[f], v => { s[f] = rgbStr(toRGB(v), alphaOf(s[f])); }]));
  const ch = S.style.chorus || {};
  const chorusSlots = ["primary_color", "secondary_color"].filter(f => f in ch).map(f =>
    [`ch${f}`, f, () => ch[f], v => { ch[f] = rgbStr(toRGB(v), alphaOf(ch[f])); }])
    .concat("glow_colour" in ch ? [["chglow", "glow_colour", () => ch.glow_colour, v => { ch.glow_colour = rgbStr(toRGB(v)).replace(/ /g, ""); }]] : []);

  const roleMin = { sung: 7, unsung: 3, lead: 3, t_accent: 4.5, t_text: 4.5 };
  const drawSlots = () => {
    const sung = toRGB(K().primary_color), uns = toRGB(K().secondary_color);
    const slotHTML = (set, against) => set.map(([id, label, get]) => {
      const c = toRGB(get()), r = ratio(c, against(id)), min = roleMin[id];
      return `<button type="button" class="slot" data-id="${id}"><span class="sw" style="background:${hex(c)}"></span>
        <span class="sl">${esc(dt(label) === label ? label : dt(label))}<br><span class="muted">${hex(c)} · ${r.toFixed(1)}:1 ${min ? (r >= min ? `<span class="ok">✓</span>` : `<span class="warn">✗</span>`) : ""}</span></span></button>`;
    }).join("");
    $("#cs").innerHTML = slotHTML(SLOTS(), () => bg);
    if ($("#csing")) $("#csing").innerHTML = slotHTML(singerSlots, () => bg);
    if ($("#cch")) $("#cch").innerHTML = slotHTML(chorusSlots, () => bg);
    const all = [...SLOTS(), ...singerSlots, ...chorusSlots];
    body.querySelectorAll(".slot").forEach(el => el.onclick = () => {
      const s = all.find(x => x[0] === el.dataset.id);
      swatchPop(el, rows, s, roleMin[s[0]], bg, () => { touch(); drawSlots(); });
    });
    // warnings
    const w = [];
    const rs = ratio(sung, bg), ru = ratio(uns, bg), rp = ratio(sung, uns);
    if (ru < 3) w.push(dt("w_unsung", ru.toFixed(1)));
    if (rs < 7) w.push(dt("w_sung", rs.toFixed(1)));
    if (rp < 1.6) w.push(dt("w_pair", rp.toFixed(1)));
    if (K().lead_in_color && hex(toRGB(K().lead_in_color)) !== hex(sung)) w.push(dt("w_lead"));
    $("#cwarn").innerHTML = w.length ? `<div class="blocked"><ul>${w.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>` : `<p class="ok">${dt("all_good")}</p>`;
  };
  drawCombos(); drawSlots();
}

/* proposed tones only: rows of the cover's colours, each tone marked for contrast and harmony */
function swatchPop(anchor, rows, slot, min, against, done) {
  document.querySelectorAll(".swpop").forEach(x => x.remove());
  const [id, , get, set] = slot;
  const others = SLOTS().filter(s => s[0] !== id && ["sung", "unsung"].includes(s[0])).map(s => toRGB(s[2]()));
  const pop = document.createElement("div");
  pop.className = "swpop";
  pop.innerHTML = `<div class="muted">${dt("pick")} · ${dt("pick_hint")}</div>
    ${rows.map((r, ri) => `<div class="swrow">${r.src ? `<span class="swsrc" style="background:${hex(r.src)}"></span>` : `<span class="swsrc neutral"></span>`}
      ${r.tones.map((c, ti) => {
        const ok = !min || ratio(c, against) >= min, good = harmonious(c, others);
        return `<button type="button" class="swb ${ok ? "" : "dim"}" data-r="${ri}" data-t="${ti}" style="background:${hex(c)}" title="${hex(c)} · ${ratio(c, against).toFixed(1)}:1">${good && ok ? "★" : ""}</button>`;
      }).join("")}</div>`).join("") || `<p class="muted">${dt("no_cover")}</p>`}
    <label class="row muted" style="margin-top:6px">${dt("any")}<input type="color" value="${hex(toRGB(get()))}"><span class="muted">${dt("any_warn")}</span></label>`;
  pop.querySelectorAll(".swb").forEach(b => b.onclick = () => { set(rows[b.dataset.r].tones[b.dataset.t]); pop.remove(); done(); });
  $("input[type=color]", pop).onchange = e => { set(e.target.value); pop.remove(); done(); };
  anchor.after(pop);
  setTimeout(() => document.addEventListener("click", function off(ev) {
    if (!pop.contains(ev.target) && !anchor.contains(ev.target)) { pop.remove(); document.removeEventListener("click", off); }
  }), 0);
}

/* ---------- Title card ---------- */
function titleSpec(S) {
  if (!S.tc) {
    const old = S.style && S.style.title_card;
    S.tc = S.title_card && S.title_card.artist ? S.title_card : old && old.artist ? old : titleDefaults(S);
  }
  return S.tc;
}
/* KARAOKE and the name take the cover's accent: the commonest hue among the clearly coloured
   pixels, brought to 4.6:1 on black (title rule ≥ 4.5). Clusters do not work here: k-means
   averages red make-up into the dark around it, and a bluish face outweighs it */
const WARM = 2;   // 1.5 already turns Simins red; Vampires' teal forest would need 4
function coverAccent(S) {
  const img = S.pal && S.pal.img;
  if (!img) return null;
  const c = document.createElement("canvas"), n = 120;
  c.width = n; c.height = Math.max(1, Math.round(n * img.height / img.width));
  const g = c.getContext("2d");
  g.drawImage(img, 0, 0, c.width, c.height);
  const d = g.getImageData(0, 0, c.width, c.height).data, bins = Array.from({ length: 36 }, () => []);
  for (let i = 0; i < d.length; i += 4) {
    const [h, s, l] = toHSL([d[i], d[i + 1], d[i + 2]]);
    if (s > 0.4 && l > 0.2 && l < 0.8) bins[Math.floor(h / 10) % 36].push([h, s]);
  }
  const all = bins.reduce((a, b) => a + b.length, 0);
  if (all < d.length / 4 * 0.01) return null;          // a black-and-white sleeve has no accent
  // reds, oranges and magentas count WARM× (the approved cards picked them over a bigger sky or sea)
  const warm = i => i * 10 < 50 || i * 10 >= 290 ? WARM : 1;
  const w = i => warm(i) * [-1, 0, 1].reduce((a, k) => a + bins[(i + k + 36) % 36].reduce((x, [, s]) => x + s, 0), 0);
  let best = 0;
  for (let i = 1; i < 36; i++) if (w(i) > w(best)) best = i;
  const pts = [-1, 0, 1].flatMap(k => bins[(best + k + 36) % 36]);
  // mean hue on the circle, median saturation
  const hx = pts.reduce((a, [h]) => a + Math.cos(h * Math.PI / 180), 0), hy = pts.reduce((a, [h]) => a + Math.sin(h * Math.PI / 180), 0);
  const hue = (Math.atan2(hy, hx) * 180 / Math.PI + 360) % 360;
  const sat = pts.map(([, s]) => s).sort((a, b) => a - b)[Math.floor(pts.length / 2)];
  return hex(toneFor(hue, Math.min(1, Math.max(sat, 0.45)), [0, 0, 0], 4.6));
}
/* Default title approved on Painfully Alive, 08.12.2026.
   White KARAOKE with equal breathing room above/below, left cover,
   white DM Sans ExtraBold title first, grey DM Sans artist below. */
function titleDefaults(S) {
  const parts = S.artist ? [S.artist, S.title] : CUR.split(" - ");
  const spec = {
  "v": 2,
  "mode": "inside",
  "seconds": 5,
  "bg": {
    "type": "color",
    "color": "#000000",
    "blur": 18,
    "dim": 55
  },
  "mx": 10.4,
  "my": 13.9,
  "top_ratio": 0.8,
  "karaoke": {
    "show": true,
    "text": "KARAOKE",
    "font": "ArchivoBlack-Regular.ttf",
    "color": "#ffffff",
    "fill": 75,
    "cap": 100,
    "gap": 133.44
  },
  "cover": {
    "show": true,
    "side": "left",
    "size": 540,
    "gap": 120
  },
  "align": "left",
  "equal": false,
  "gap": 18,
  "lead": 0.5,
  "entity": 1.5,
  "artist_max": 1.3,
  "artist": {
    "text": "",
    "font": "DMSans-VariableFont_opsz,wght.ttf",
    "color": "#a6a6a6",
    "case": "lower",
    "tracking": 0,
    "scale": 55,
    "px": 0,
    "outline": 0,
    "outline_color": "#000000",
    "shadow": 0,
    "shadow_color": "#000000",
    "sx": 0,
    "sy": 4,
    "fit": "block"
  },
  "title": {
    "text": "",
    "font": "DMSans-VariableFont_opsz,wght.ttf",
    "color": "#ffffff",
    "case": "upper",
    "tracking": 0,
    "scale": 94,
    "px": 156,
    "outline": 0,
    "outline_color": "#000000",
    "shadow": 0,
    "shadow_color": "#000000",
    "sx": 0,
    "sy": 4,
    "fit": "block",
    "weight": 800
  },
  "extra": {
    "text": "",
    "font": "Merriweather-96pt-Bold.ttf",
    "color": "#ffffff",
    "case": "upper",
    "tracking": 0,
    "scale": 38,
    "px": 0,
    "outline": 0,
    "outline_color": "#000000",
    "shadow": 0,
    "shadow_color": "#000000",
    "sx": 0,
    "sy": 4,
    "fit": "block"
  },
  "title_first": true
};
  spec.artist.text = balance(parts[0] || "", 12);
  spec.title.text = balance(parts.slice(1).join(" - ") || "", 10);
  return spec;
}

const CASES = { upper: s => s.toUpperCase(), lower: s => s.toLowerCase(), title: s => s.replace(/\S+/g, w => w[0].toUpperCase() + w.slice(1).toLowerCase()), keep: s => s };

async function drawTitle(cv, spec, coverImg) {
  const W = 1920, H = 1080, g = cv.getContext("2d");
  cv.width = W; cv.height = H;
  const fams = {};
  for (const f of new Set([spec.karaoke.font, spec.artist.font, spec.title.font, spec.extra.font,
    spec.artist.num_font, spec.title.num_font, spec.extra.num_font].filter(Boolean))) fams[f] = await faceReady(f);
  const fam = f => `"${fams[String(f).split("|")[0]] || "system-ui"}", system-ui`;
  if (spec.v >= 2) return drawTitle2(g, spec, coverImg, fam);
  g.fillStyle = spec.bg.color || "#000"; g.fillRect(0, 0, W, H);
  if (spec.bg.type === "cover" && coverImg) {
    const s = Math.max(W / coverImg.width, H / coverImg.height);
    g.filter = `blur(${spec.bg.blur || 0}px)`;
    g.drawImage(coverImg, (W - coverImg.width * s) / 2, (H - coverImg.height * s) / 2, coverImg.width * s, coverImg.height * s);
    g.filter = "none";
    g.fillStyle = `rgba(0,0,0,${(spec.bg.dim || 0) / 100})`; g.fillRect(0, 0, W, H);
  }
  const mx = W * spec.mx / 100, my = H * spec.my / 100, colW0 = W - 2 * mx;
  const boxes = [];
  const measure = (txt, font, px, tr) => { g.font = `${wt(font)}${px}px ${fam(font)}`; g.letterSpacing = `${tr || 0}px`;
    const m = g.measureText(txt); return { w: m.width - (tr || 0), asc: m.actualBoundingBoxAscent, desc: m.actualBoundingBoxDescent }; };
  // KARAOKE: full width between the margins, letters at fill% of their largest size, the rest spacing
  let top = my;
  if (spec.karaoke.show && spec.karaoke.text) {
    const t = spec.karaoke.text, n = [...t].length;
    const w100 = measure(t, fk(spec.karaoke), 100, 0).w;
    const px = 100 * colW0 / w100 * spec.karaoke.fill / 100;
    const m = measure(t, fk(spec.karaoke), px, 0);
    const tr = n > 1 ? (colW0 - m.w) / (n - 1) : 0;
    g.font = `${wt(fk(spec.karaoke))}${px}px ${fam(fk(spec.karaoke))}`; g.letterSpacing = "0px"; g.fillStyle = spec.karaoke.color; g.textBaseline = "alphabetic";
    let x = mx;
    for (const ch of t) { g.fillText(ch, x, top + m.asc); x += g.measureText(ch).width + tr; }
    boxes.push({ name: "KARAOKE", x: mx, y: top, w: colW0, h: m.asc + m.desc, color: spec.karaoke.color });
    top += m.asc + m.desc + spec.karaoke.gap;
  }
  const areaH = H - my - top;
  // cover square
  let colX = mx, colW = colW0, cy = top + areaH / 2;
  if (spec.cover.show && coverImg) {
    const cs = spec.cover.size || areaH;
    const cx = spec.cover.side === "right" ? W - mx - cs : mx;
    const s = Math.max(cs / coverImg.width, cs / coverImg.height);
    g.save(); g.beginPath(); g.rect(cx, cy - cs / 2, cs, cs); g.clip();
    g.drawImage(coverImg, cx + (cs - coverImg.width * s) / 2, cy - cs / 2 + (cs - coverImg.height * s) / 2, coverImg.width * s, coverImg.height * s);
    g.restore();
    colW = colW0 - cs - spec.cover.gap;
    colX = spec.cover.side === "right" ? mx : mx + cs + spec.cover.gap;
  }
  // text block: artist, title, extra; every line sized to the column, then shrunk to fit
  const lines = [];
  for (const key of (spec.title_first ? ["title", "artist", "extra"] : ["artist", "title", "extra"])) {
    const e = spec[key];
    for (const raw of String(e.text || "").split("\n").map(s => s.trim()).filter(Boolean)) {
      const txt = (CASES[e.case] || CASES.keep)(raw);
      lines.push({ e, txt, key });
    }
  }
  const widest = {};
  for (const l of lines) widest[l.key] = Math.max(widest[l.key] || 0, measure(l.txt, fk(l.e), 100, l.e.tracking).w);
  for (const l of lines) {
    const ref = spec.equal ? measure(l.txt, fk(l.e), 100, l.e.tracking).w : widest[l.key];
    l.px = l.e.px || 100 * colW * l.e.scale / 100 / ref;
  }
  // the song title stays the largest thing in the block (title-card rule)
  const tp = Math.min(...lines.filter(l => l.key === "title").map(l => l.px));
  if (isFinite(tp)) lines.forEach(l => { if (l.key !== "title" && !l.e.px) l.px = Math.min(l.px, tp * 0.8); });
  const blockH = () => lines.reduce((s, l) => { const m = measure(l.txt, fk(l.e), l.px, l.e.tracking); return s + m.asc + m.desc; }, 0) + spec.gap * Math.max(0, lines.length - 1);
  let bh = blockH();
  if (bh > areaH) { const f = areaH / bh; lines.forEach(l => { if (!l.e.px || f < 1) l.px *= f; }); bh = blockH(); }
  let y = cy - bh / 2;
  for (const l of lines) {
    const m = measure(l.txt, fk(l.e), l.px, l.e.tracking);
    const x = spec.align === "center" ? colX + (colW - m.w) / 2 : spec.align === "right" ? colX + colW - m.w : colX;
    g.font = `${wt(fk(l.e))}${l.px}px ${fam(fk(l.e))}`; g.letterSpacing = `${l.e.tracking || 0}px`;
    g.shadowColor = l.e.shadow ? l.e.shadow_color : "transparent"; g.shadowBlur = l.e.shadow || 0;
    g.shadowOffsetX = l.e.shadow ? l.e.sx : 0; g.shadowOffsetY = l.e.shadow ? l.e.sy : 0;
    if (l.e.outline > 0) { g.lineJoin = "round"; g.lineWidth = l.e.outline * 2; g.strokeStyle = l.e.outline_color; g.strokeText(l.txt, x, y + m.asc); g.shadowColor = "transparent"; }
    g.fillStyle = l.e.color; g.fillText(l.txt, x, y + m.asc);
    g.shadowColor = "transparent";
    boxes.push({ name: l.txt, x, y, w: m.w, h: m.asc + m.desc, color: l.e.color });
    y += m.asc + m.desc + spec.gap;
  }
  g.letterSpacing = "0px";
  return boxes;
}

/* layout v2 (titleDefaults): everything placed by measured ink, not by font boxes — the tool that made the
   approved cards (title_karaoke_top.py) works on pixels, and font boxes missed by ~11 px */
function drawTitle2(g, spec, coverImg, fam) {
  const W = 1920, H = 1080;
  g.fillStyle = spec.bg.color || "#000"; g.fillRect(0, 0, W, H);
  if (spec.bg.type === "cover" && coverImg) {
    const s = Math.max(W / coverImg.width, H / coverImg.height);
    g.filter = `blur(${spec.bg.blur || 0}px)`;
    g.drawImage(coverImg, (W - coverImg.width * s) / 2, (H - coverImg.height * s) / 2, coverImg.width * s, coverImg.height * s);
    g.filter = "none";
    g.fillStyle = `rgba(0,0,0,${(spec.bg.dim || 0) / 100})`; g.fillRect(0, 0, W, H);
  }
  g.textBaseline = "alphabetic";
  const ink = (txt, font, px, tr) => { g.font = `${wt(font)}${px}px ${fam(font)}`; g.letterSpacing = `${tr || 0}px`;
    const m = g.measureText(txt);
    return { l: m.actualBoundingBoxLeft, w: m.actualBoundingBoxLeft + m.actualBoundingBoxRight - (tr || 0), asc: m.actualBoundingBoxAscent, desc: m.actualBoundingBoxDescent }; };
  /* An element may set its digits in another face (Piroman: letters Pochaevsk, "17" Shafarik).
     The line is then a row of runs; the digits are scaled so their height matches the letters'. */
  const runsOf = (l, px) => {
    const parts = l.txt.split(/(\d+)/).filter(Boolean);
    const letters = parts.filter(t => !/^\d+$/.test(t)).join("").trim();
    const capL = letters ? ink(letters.toUpperCase(), fk(l.e), px, 0).asc : 0;   // cap height even for lower-case letters
    let x = 0;
    return parts.map(t => {
      const num = /^\d+$/.test(t), font = num ? l.e.num_font : fk(l.e);
      const rpx = num && capL ? px * capL / ink(t, font, px, 0).asc : px;
      g.font = `${wt(font)}${rpx}px ${fam(font)}`; g.letterSpacing = `${l.e.tracking || 0}px`;
      const m = g.measureText(t), r = { t, font, px: rpx, x, m };
      x += m.width;
      return r;
    });
  };
  const lineInk = (l, px) => {
    if (!l.e.num_font || !/\d/.test(l.txt)) return ink(l.txt, fk(l.e), px, l.e.tracking);
    const rs = runsOf(l, px), a = rs[0], z = rs[rs.length - 1];
    return { l: a.m.actualBoundingBoxLeft, w: a.m.actualBoundingBoxLeft + z.x + z.m.actualBoundingBoxRight - (l.e.tracking || 0),
      asc: Math.max(...rs.map(r => r.m.actualBoundingBoxAscent)), desc: Math.max(...rs.map(r => r.m.actualBoundingBoxDescent)) };
  };
  const mx = W * spec.mx / 100, colW0 = W - 2 * mx;
  // a hard sleeve edge below reads closer, so the top margin is top_ratio of the bottom one
  const tot = 2 * H * spec.my / 100, tr0 = spec.top_ratio || 1;
  const myTop = tot * tr0 / (1 + tr0), myBot = tot - myTop;
  const boxes = [];
  // KARAOKE height first: the letters are a fixed ink height, the width follows the composition
  const K = spec.karaoke, kt = K.show && K.text ? [...K.text] : [];
  let kpx = 0, kh = 0, kasc = 0;
  if (kt.length) {
    const m100 = ink(K.text, fk(K), 100, 0);
    kpx = K.cap > 0 ? 100 * K.cap / m100.asc : 100 * colW0 / m100.w * (K.fill || 75) / 100;
    const m = ink(K.text, fk(K), kpx, 0); kasc = m.asc; kh = m.asc + m.desc;
  }
  const areaTop = myTop + (kh ? kh + K.gap : 0), areaH = H - myBot - areaTop;
  const cs = spec.cover.show && coverImg ? (spec.cover.size || areaH) : 0, cgap = cs ? spec.cover.gap : 0;
  const colW = colW0 - cs - cgap;
  // text block: every line to the column width (equal = the "square"), then the whole block shrunk to the sleeve
  const lines = [];
  for (const key of (spec.title_first ? ["title", "artist", "extra"] : ["artist", "title", "extra"])) {
    const e = spec[key];
    for (const raw of String(e.text || "").split("\n").map(s => s.trim()).filter(Boolean))
      lines.push({ e, key, txt: (CASES[e.case] || CASES.keep)(raw) });
  }
  const widest = {};
  for (const l of lines) widest[l.key] = Math.max(widest[l.key] || 0, lineInk(l, 100).w);
  const own = l => spec.equal || l.e.fit === "line";
  for (const l of lines) l.px = l.e.px || 100 * colW * l.e.scale / 100 / (own(l) ? lineInk(l, 100).w : widest[l.key]);
  if (!spec.equal && !lines.some(l => l.e.fit)) {
    const tp = Math.min(...lines.filter(l => l.key === "title").map(l => l.px));
    if (isFinite(tp)) lines.forEach(l => { if (l.key !== "title" && !l.e.px) l.px = Math.min(l.px, tp * 0.8); });
  }
  // leading in shares of the cap height; between artist and title `entity` times that
  const cap = l => ink("H", fk(l.e), l.px, 0).asc;
  // the name may outgrow the title only so far (approved cards: 1.0–1.3), or a long title goes thin
  const tl = lines.find(l => l.key === "title");
  if (tl && spec.artist_max > 0) {
    const most = spec.artist_max * cap(tl);
    lines.forEach(l => { if (l.key === "artist" && !l.e.px && l.e.fit !== "fill") l.px *= Math.min(1, most / cap(l)); });
  }
  // "across the whole block": as wide as the widest of the other lines (scale % of it); tracking does not
  // scale with the size, so measure again once
  const fills = lines.filter(l => l.e.fit === "fill" && !l.e.px), rest = lines.filter(l => !fills.includes(l));
  if (fills.length && rest.length) {
    const w = Math.max(...rest.map(l => lineInk(l, l.px).w));
    for (let k = 0; k < 2; k++) fills.forEach(l => { l.px *= w * l.e.scale / 100 / lineInk(l, l.px).w; });
  }
  const syOf = l => l.sy || l.e.vy || 1;
  let entityH = false;
  const gapAfter = i => { const a = lines[i], b = lines[i + 1], base = (spec.lead ?? 0.6) * (cap(a) + cap(b)) / 2;
    // a name stretched to the sleeve is no measure of anything: the gap under it is `entity`
    // times the title's own leading (approved cards 28.10, --artist-fill 2)
    if (entityH && a.key === "artist" && b.key !== "artist") { const m = lineInk(b, b.px);
      // base_bottom measures as the eye does: from the name's letter line to the title's top, in the
      // title's height without its tails (the tails of р, 7 and Х do not count)
      if (spec.base_bottom) return spec.entity_h * m.asc * syOf(b) - lineInk(a, a.px).desc * syOf(a);
      return spec.entity_h * (m.asc + m.desc) * syOf(b); }
    if (spec.artist_fill && a.key === "artist" && b.key !== "artist") return (spec.lead ?? 0.6) * cap(b) * syOf(b) * (spec.entity || 1);
    return a.key === b.key ? base : base * (spec.entity || 1); };
  const layout = () => {
    let h = 0, w = 0;
    lines.forEach((l, i) => { l.m = lineInk(l, l.px); h += (l.m.asc + l.m.desc) * syOf(l) + (i < lines.length - 1 ? gapAfter(i) : 0); w = Math.max(w, l.m.w); });
    // base_bottom: the block ends where the last line stands, not at its tails (р, 7): that is the edge the eye sees
    const z = lines[lines.length - 1];
    if (spec.base_bottom && z) h -= z.m.desc * syOf(z);
    return { h, w };
  };
  let blk = layout();
  const limit = cs || areaH;
  // the block as large as the sleeve height and the column width both allow
  const f = Math.min(limit / blk.h, colW / blk.w);
  if (Math.abs(f - 1) > 1e-3) { lines.forEach(l => { if (!l.e.px || f < 1) l.px *= f; }); blk = layout(); }
  /* A block held back by the column width leaves the sleeve taller than the text. The name
     then grows in height only, so its top meets the sleeve top and the title its bottom
     (approved cards 28.10: the artist's top = the sleeve's top). */
  if (spec.artist_fill && cs && blk.h < cs - 1) {
    const arts = lines.filter(l => l.key === "artist");
    const ah = arts.reduce((n, l) => n + l.m.asc + l.m.desc, 0);
    if (ah > 0) { const k = 1 + (cs - blk.h) / ah; arts.forEach(l => { l.sy = k; }); blk = layout(); }
  }
  /* entity_h: the gap from name to title in heights of the title line, sizes kept. What that
     frees is shared out by `pull`: the name moves toward the middle `pull` times as far as the
     title does (Piroman 29.10: half a title height, the name twice as far). */
  if (spec.entity_h > 0 && lines.some(l => l.key === "artist") && lines.some(l => l.key !== "artist")) { entityH = true; blk = layout(); }
  // the composition (sleeve + gap + block) is centred; KARAOKE runs from its left edge to its right edge
  const compW = cs + cgap + blk.w, x0 = mx + (colW0 - compW) / 2, cy = areaTop + areaH / 2;
  const coverX = spec.cover.side === "right" ? x0 + blk.w + cgap : x0;
  const textX = spec.cover.side === "right" ? x0 : x0 + cs + cgap;
  if (cs) {
    const s = Math.max(cs / coverImg.width, cs / coverImg.height);
    g.save(); g.beginPath(); g.rect(coverX, cy - cs / 2, cs, cs); g.clip();
    g.drawImage(coverImg, coverX + (cs - coverImg.width * s) / 2, cy - cs / 2 + (cs - coverImg.height * s) / 2, coverImg.width * s, coverImg.height * s);
    g.restore();
  }
  if (kt.length) {
    g.font = `${wt(fk(K))}${kpx}px ${fam(fk(K))}`; g.letterSpacing = "0px"; g.fillStyle = K.color;
    const adv = kt.map(ch => g.measureText(ch).width);
    const first = g.measureText(kt[0]), last = g.measureText(kt[kt.length - 1]);
    const inkW = first.actualBoundingBoxLeft + adv.slice(0, -1).reduce((a, b) => a + b, 0) + last.actualBoundingBoxRight;
    const tr = kt.length > 1 ? (compW - inkW) / (kt.length - 1) : 0;
    let x = x0 + first.actualBoundingBoxLeft;
    kt.forEach((ch, i) => { g.fillText(ch, x, myTop + kasc); x += adv[i] + tr; });
    boxes.push({ name: K.text, x: x0, y: myTop, w: compW, h: kh, color: K.color });
  }
  let y = cy - blk.h / 2;
  if (spec.pull > 0 && blk.h < limit) { const slack = limit - blk.h; y = cy - limit / 2 + slack * spec.pull / (spec.pull + 1); }
  lines.forEach((l, i) => {
    const m = l.m, sy = syOf(l);
    const left = spec.align === "center" ? textX + (blk.w - m.w) / 2 : spec.align === "right" ? textX + blk.w - m.w : textX;
    const x = left + m.l;
    g.font = `${wt(fk(l.e))}${l.px}px ${fam(fk(l.e))}`; g.letterSpacing = `${l.e.tracking || 0}px`;
    g.shadowColor = l.e.shadow ? l.e.shadow_color : "transparent"; g.shadowBlur = l.e.shadow || 0;
    g.shadowOffsetX = l.e.shadow ? l.e.sx : 0; g.shadowOffsetY = l.e.shadow ? l.e.sy : 0;
    g.save(); g.translate(x, y + m.asc * sy); g.scale(1, sy);
    const rs = l.e.num_font && /\d/.test(l.txt) ? runsOf(l, l.px) : [{ t: l.txt, font: fk(l.e), px: l.px, x: 0 }];
    for (const r of rs) {
      g.font = `${wt(r.font)}${r.px}px ${fam(r.font)}`;
      if (l.e.outline > 0) { g.lineJoin = "round"; g.lineWidth = l.e.outline * 2; g.strokeStyle = l.e.outline_color; g.strokeText(r.t, r.x, 0); g.shadowColor = "transparent"; }
      g.fillStyle = l.e.color; g.fillText(r.t, r.x, 0);
    }
    g.restore();
    g.shadowColor = "transparent";
    boxes.push({ name: l.txt, x: left, y, w: m.w, h: (m.asc + m.desc) * sy, color: l.e.color });
    y += (m.asc + m.desc) * sy + (i < lines.length - 1 ? gapAfter(i) : 0);
  });
  g.letterSpacing = "0px";
  return boxes;
}

async function subTitle(body, base, S, autoSave) {
  await loadFonts().catch(() => {});
  const spec = titleSpec(S), v2 = spec.v >= 2;
  let coverImg = null;
  if (S.cover) { coverImg = new Image(); coverImg.src = `/api/tracks/${enc(base)}/cover-image`; try { await loaded(coverImg); } catch (e) { coverImg = null; } }
  const elRows = key => `
    ${field(dt("t_lines"), "d.t_el", `<textarea data-t="${key}.text" rows="2" style="font-family:inherit"></textarea>`)}
    <div class="span"><div class="charp">
      <div class="cfont"><span data-font="${key}"></span>${ccol("data-t", `${key}.color`, dt("t_colour"))}</div>
      <div class="cgrid">
        ${cnum("data-t", `${key}.px`, "tT", dt("t_px"), 1, 'min="0"')}${cnum("data-t", `${key}.scale`, "%", dt("t_scale"), 1, 'min="15" max="100"')}
        ${cnum("data-t", `${key}.tracking`, "VA", dt("t_tracking"), 1, 'min="-10" max="60"')}
        ${v2 ? cnum("data-t", `${key}.vy`, "↕", dt("t_sy"), 0.05, 'min="0.5" max="3"') : ""}
        ${v2 ? `<label class="cn" title="${esc(dt("t_fit"))}"><span class="ci">↔</span><select data-t="${key}.fit"><option value="line">${dt("f_line")}</option><option value="block">${dt("f_block")}</option><option value="fill">${dt("f_fill")}</option></select>${info("d.t_fit")}</label>` : "<span></span>"}
        <span class="cpair">${cnum("data-t", `${key}.outline`, "◯", dt("t_outline"), 1, 'min="0" max="16"')}${ccol("data-t", `${key}.outline_color`, dt("t_outline_c"))}</span>
        <span class="cpair">${cnum("data-t", `${key}.shadow`, "◪", dt("t_shadow"), 1, 'min="0" max="60"')}${ccol("data-t", `${key}.shadow_color`, dt("t_shadow_c"))}</span>
        ${cnum("data-t", `${key}.sx`, "◪→", dt("t_shadow_xy") + " X")}${cnum("data-t", `${key}.sy`, "◪↓", dt("t_shadow_xy") + " Y")}
      </div>
      <div class="ctogs">${cseg("data-t", `${key}.case`, CASE_TITLE(), dt("t_case"))}</div>
    </div></div>`;
  // the preview sits pinned above the settings, small; it folds down to the buttons row
  body.innerHTML = `
    <div class="tstrip" id="tstrip"><canvas id="tcv"></canvas>
      <div class="tside">
        <div class="row tbtns"><button class="primary" type="button" id="tsave">${dt("t_save")}</button>${info("d.t_save")}
          <button type="button" id="treset">${dt("t_reset")}</button>${info("d.t_reset")}
          <button type="button" class="small" id="tfold"></button></div>
        <div class="tinfo"><canvas id="tth" width="160" height="90" hidden></canvas>
          <div class="grow"><b>${dt("t_checks")}</b><div id="tchk"></div></div></div>
        <div id="tmsg"></div></div>
      <canvas id="tth2" width="320" height="180" hidden></canvas></div>
    <div id="tg" class="tdense">
    ${group(dt("t_mode"), "d.t_mode", `
      ${field(dt("t_mode"), "d.t_mode", `<select data-t="mode"><option value="inside">${dt("t_inside")}</option><option value="none">${dt("t_none")}</option><option value="extra" disabled>${dt("t_extra")}</option></select>`)}
      ${field(dt("t_secs"), null, `<input type="number" min="1" max="5" step="0.5" data-t="seconds" data-num style="max-width:90px">`)}
      ${field(dt("t_bg"), null, `<select data-t="bg.type"><option value="color">${dt("t_bg_color")}</option>${S.cover ? `<option value="cover">${dt("t_bg_cover")}</option>` : ""}</select>`)}
      ${field(dt("t_bg_color"), null, `<input type="color" data-t="bg.color">`)}
      ${field(dt("t_blur"), null, `<input type="range" min="0" max="60" data-t="bg.blur" data-num>`)}
      ${field(dt("t_dim"), null, `<input type="range" min="0" max="90" data-t="bg.dim" data-num>`)}
      ${field(dt("t_margins"), "d.t_margins", `<span class="row"><input type="number" min="0" max="20" step="0.1" data-t="mx" data-num style="max-width:80px"><input type="number" min="0" max="20" step="0.1" data-t="my" data-num style="max-width:80px"></span>`)}
      ${v2 ? field(dt("t_topratio"), "d.t_topratio", `<input type="number" min="0.5" max="1.5" step="0.05" data-t="top_ratio" data-num style="max-width:80px">`) : ""}`, true)}
    ${group(dt("t_karaoke"), "d.t_karaoke", `
      ${field(dt("t_show"), null, `<input type="checkbox" data-t="karaoke.show">`)}
      ${field(dt("t_text"), null, `<input data-t="karaoke.text">`)}
      <div class="span"><div class="charp">
        <div class="cfont"><span data-font="karaoke"></span>${ccol("data-t", "karaoke.color", dt("t_colour"))}</div>
        <div class="cgrid">
          ${v2 ? cnum("data-t", "karaoke.cap", "tT", dt("t_cap"), 1, 'min="0" max="250"') : ""}${cnum("data-t", "karaoke.fill", "%", dt("t_fill"), 1, 'min="40" max="100"')}
          ${cnum("data-t", "karaoke.gap", "⇣", dt("t_gap"), 1, 'min="0" max="200"')}
        </div></div></div>`)}
    ${group(dt("t_cover"), null, `
      ${field(dt("t_show"), null, `<input type="checkbox" data-t="cover.show">`)}
      ${field(dt("t_side"), null, `<select data-t="cover.side"><option value="left">${dt("left")}</option><option value="right">${dt("right")}</option></select>`)}
      ${field(dt("t_size"), null, `<input type="number" min="0" max="900" data-t="cover.size" data-num style="max-width:100px">`)}
      ${field(dt("t_gap"), null, `<input type="range" min="0" max="200" data-t="cover.gap" data-num>`)}`)}
    ${group(dt("t_block"), null, `
      ${field("Title before artist / Название перед исполнителем", null, `<input type="checkbox" data-t="title_first">`)}
      ${field(dt("t_align"), null, `<select data-t="align"><option value="left">${dt("a_left")}</option><option value="center">${dt("a_center")}</option><option value="right">${dt("a_right")}</option></select>`)}
      ${field(dt("t_equal"), null, `<input type="checkbox" data-t="equal">`)}
      ${v2 ? field(dt("t_lead"), "d.t_lead", `<input type="range" min="0" max="1.5" step="0.05" data-t="lead" data-num>`)
        + field(dt("t_entity"), null, `<input type="range" min="1" max="4" step="0.1" data-t="entity" data-num>`)
        + field(dt("t_amax"), null, `<input type="number" min="0" max="3" step="0.1" data-t="artist_max" data-num style="max-width:80px">`)
        + field(dt("t_afill"), null, `<input type="checkbox" data-t="artist_fill">`)
        + field(dt("t_enth"), null, `<input type="number" min="0" max="3" step="0.05" data-t="entity_h" data-num style="max-width:80px">`)
        + field(dt("t_pull"), null, `<input type="number" min="0" max="5" step="0.5" data-t="pull" data-num style="max-width:80px">`)
        : field(dt("t_linegap"), null, `<input type="range" min="0" max="120" data-t="gap" data-num>`)}`)}
    ${group(dt("t_artist"), "d.t_el", elRows("artist"), true)}
    ${group(dt("t_titleel"), "d.t_el", elRows("title"), true)}
    ${group(dt("t_extra_el"), "d.t_el", elRows("extra"))}</div>
    <h2 style="margin-top:14px">${dt("t_current")}</h2><div id="tcur"></div>`;
  const strip = $("#tstrip"), foldBtn = $("#tfold");
  const setFold = f => { strip.classList.toggle("folded", f); foldBtn.textContent = f ? dt("t_prev_show") : dt("t_prev_hide"); try { localStorage.setItem("dkm.tprev.folded", f ? "1" : ""); } catch (e) {} };
  let folded = false; try { folded = localStorage.getItem("dkm.tprev.folded") === "1"; } catch (e) {}
  setFold(folded);
  foldBtn.onclick = () => setFold(!strip.classList.contains("folded"));
  const cv = $("#tcv");
  const path = k => k.split(".");
  const getP = k => path(k).reduce((o, x) => o?.[x], spec);
  const setP = (k, v) => { const ps = path(k), last = ps.pop(); ps.reduce((o, x) => o[x], spec)[last] = v; };
  let busy = null;
  const redraw = async () => {
    const boxes = await drawTitle(cv, spec, coverImg);
    $("#tth").getContext("2d").drawImage(cv, 0, 0, 160, 90);
    const t2 = $("#tth2").getContext("2d"); t2.imageSmoothingEnabled = false; t2.drawImage($("#tth"), 0, 0, 320, 180);
    // checks: contrast against what is actually behind each piece, the duration corner
    const g = cv.getContext("2d"), out = [];
    const bgC = spec.bg.type === "cover" ? null : toRGB(spec.bg.color);
    for (const b of boxes) {
      const behind = bgC || (() => { const d = g.getImageData(Math.max(0, b.x - 30), Math.max(0, b.y - 30), 20, 20).data; let s = [0, 0, 0]; for (let i = 0; i < d.length; i += 4) { s[0] += d[i]; s[1] += d[i + 1]; s[2] += d[i + 2]; } return s.map(x => x / (d.length / 4)); })();
      const r = ratio(toRGB(b.color), behind);
      out.push(`<div>${r >= 4.5 ? `<span class="ok">✓</span>` : `<span class="warn">✗</span>`} ${esc(b.name.slice(0, 30))} — ${r.toFixed(1)}:1</div>`);
      if (b.x + b.w > 1920 * 0.86 && b.y + b.h > 1080 * 0.86) out.push(`<div class="warn">${dt("t_corner")}</div>`);
    }
    $("#tchk").innerHTML = out.join("");
  };
  const tg = $("#tg");
  tg.querySelectorAll("[data-t]").forEach(el => {
    const k = el.dataset.t, v = getP(k);
    if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
    el.addEventListener(el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input", () => {
      setP(k, el.type === "checkbox" ? el.checked : "num" in el.dataset ? Number(el.value) : el.value);
      $("#tmsg").innerHTML = `<span class="warn">${dt("unsaved")}</span>`;
      clearTimeout(busy); busy = setTimeout(redraw, 60);
    });
  });
  tg.querySelectorAll("[data-font]").forEach(el => {
    const key = el.dataset.font;
    el.appendChild(fontButton(spec[key].font, null, (f, w) => {
      spec[key].font = f.file; if (w) spec[key].weight = w; else delete spec[key].weight;
      $("#tmsg").innerHTML = `<span class="warn">${dt("unsaved")}</span>`; redraw();
    }, { weight: spec[key].weight, vary: true }));
  });
  wireChar(tg);
  liveSummary(tg);
  const own = `/home/dimit/karaoke-gen/output/${base}/${base} (Title).png`;
  const cur = S.has_title ? own : S.style && S.style.intro && S.style.intro.existing_image;
  const curUrl = !cur ? "" : cur.includes("/output/") && cur.includes(`/${base}/`) ? fileLink(base, fileOfPath(cur))
    : cur.includes("/assets/") ? `/api/assets/file?name=${enc(fileOfPath(cur))}` : "";
  $("#tcur").innerHTML = curUrl ? (cur.match(/\.(mp4|mov|mkv)$/) ? `<video src="${curUrl}" controls style="max-width:480px"></video>` : `<img src="${curUrl}${curUrl.includes("?") ? "&" : "?"}t=${Date.now()}" style="max-width:480px;border-radius:6px" alt="">`)
    + `<div class="muted">${esc(cur)}</div>` : `<span class="muted">${esc(cur || dt("t_none_file"))}</span>`;
  // the house layout again; words, fonts, colours, duration and background stay as they are
  // made again from scratch: words from the track name, colour from the cover, the house layout
  $("#treset").onclick = () => {
    S.tc = titleDefaults(S);
    subTitle(body, base, S).then(() => { $("#tmsg").innerHTML = `<span class="warn">${dt("unsaved")}</span>`; });
  };
  $("#tsave").onclick = async () => {
    await redraw();
    const blob = await new Promise(r => cv.toBlob(r, "image/png"));
    const fd = new FormData();
    // the style on disk gets the card (server side); unsaved Design edits stay unsaved
    fd.append("image", blob, "title.png"); fd.append("spec", JSON.stringify(spec));
    try {
      const r = await api(`/api/tracks/${enc(base)}/title`, { method: "POST", body: fd });
      S.title_card = spec; S.has_title = true;
      if (S.style && S.style.karaoke) {
        (S.style.intro ||= {}).existing_image = own;
        S.style.build = S.style.build || {}; S.style.build.title_seconds = spec.mode === "none" ? 0 : Math.min(5, spec.seconds);
        S.style.title_card = spec; S.style_path = r.style_path || S.style_path;
      }
      $("#tmsg").innerHTML = `<span class="ok">${dt("t_saved", esc(r.saved))}${r.style_path ? " · " + esc(r.style_path) : ""}</span>`;
      const curBox = $("#tcur");
      if (curBox) curBox.innerHTML = `<img src="${fileLink(base, r.saved)}&t=${Date.now()}" style="max-width:480px;border-radius:6px" alt=""><div class="muted">${esc(own)}</div>`;
      if (T && T.stages) T.stages.title = true;
      document.querySelectorAll(`a.tab[href$="/title"] .dot`).forEach(d => d.classList.add("on"));
    } catch (e) { $("#tmsg").innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
  };
  await document.fonts.ready;
  await redraw();
  // fonts arrive late on the first visit: draw again once they are in
  document.fonts.ready.then(redraw);
  if (autoSave) { await new Promise(r => setTimeout(r, 400)); await redraw(); await $("#tsave").onclick(); }
}

/* ---------- End card ---------- */
async function subEnd(body, base, S) {
  const end = (S.style.end ||= {}), b = B();
  const curName = fileOfPath(end.existing_image);
  body.innerHTML = `
    ${T.slavic ? `<div class="hint"><span>${dt("e_slavic")}</span></div>` : ""}
    <div class="fields" id="eopts">
      ${field(dt("e_secs"), null, `<input type="number" min="1" max="5" step="0.5" data-b="promo_seconds" style="max-width:90px">`)}
      ${field(dt("e_fade"), null, `<input type="number" min="0" max="3" step="0.1" data-b="fade" style="max-width:90px">`)}
      ${field(dt("e_tail"), null, `<input type="number" min="0" max="5" step="0.1" data-b="tail_black" style="max-width:90px">`)}</div>
    <div class="row"><b>${dt("e_image")}</b><input type="search" id="ef" placeholder="${dt("e_filter")}" value="${S.efilter ?? "end"}">
      <label class="btn small">${dt("e_upload")}<input type="file" accept="image/*" hidden id="eup"></label></div>
    <div class="covers" id="eg" style="margin-top:8px"></div>`;
  const drawGrid = () => {
    const q = ($("#ef").value || "").toLowerCase();
    S.efilter = $("#ef").value;
    const names = S.assets.filter(n => !q || n.toLowerCase().includes(q) || n === curName);
    $("#eg").innerHTML = `<button type="button" class="cover ${!end.existing_image ? "on" : ""}" data-n=""><div style="aspect-ratio:16/9;background:#000;display:grid;place-items:center" class="muted">${dt("e_none")}</div></button>`
      + names.map(n => `<button type="button" class="cover ${n === fileOfPath(end.existing_image) ? "on" : ""}" data-n="${esc(n)}">
        <img src="/api/assets/file?name=${enc(n)}" style="aspect-ratio:16/9" loading="lazy" alt=""><span>${esc(n)}</span></button>`).join("");
    $("#eg").querySelectorAll(".cover").forEach(el => el.onclick = () => {
      end.existing_image = el.dataset.n ? `/home/dimit/karaoke-gen/assets/${el.dataset.n}` : null;
      touch(); drawGrid();
    });
  };
  $("#ef").oninput = drawGrid;
  $("#eup").onchange = async e => {
    const fd = new FormData(); fd.append("image", e.target.files[0]);
    try { const r = await api("/api/assets", { method: "POST", body: fd }); S.assets.push(r.name);
      end.existing_image = `/home/dimit/karaoke-gen/assets/${r.name}`; $("#ef").value = r.name; touch(); drawGrid(); }
    catch (err) { alert(err.message); }
  };
  drawGrid();
  bindRows($("#eopts"), [["promo_seconds", , , "num"], ["fade", , , "num"], ["tail_black", , , "num"]], B, "data-b");
}

/* ---------- every Nomad field, as it is ---------- */
function genericGroup(title, obj, help) {
  const keys = Object.keys(obj).filter(k => !k.startsWith("_") && (obj[k] === null || typeof obj[k] !== "object"));
  return group(title, help, keys.map(k => {
    const v = obj[k];
    const ctl = typeof v === "boolean" ? `<input type="checkbox" data-g="${k}">`
      : typeof v === "number" ? `<input type="number" step="any" data-g="${k}" style="max-width:140px">`
        : /^#[0-9a-f]{6}$/i.test(v || "") ? `<span class="row"><input type="color" data-gc="${k}"><input data-g="${k}" style="max-width:120px"></span>`
          : `<input data-g="${k}" placeholder="null">`;
    return field(k, null, ctl);
  }).join(""));
}
function bindGeneric(root, obj) {
  root.querySelectorAll("[data-g]").forEach(el => {
    const k = el.dataset.g, v = obj[k];
    if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
    el.addEventListener(el.type === "checkbox" ? "change" : "input", () => {
      obj[k] = el.type === "checkbox" ? el.checked : el.type === "number" ? (el.value === "" ? null : Number(el.value)) : (el.value === "" ? null : el.value);
      const c = root.querySelector(`[data-gc="${k}"]`); if (c && /^#[0-9a-f]{6}$/i.test(el.value)) c.value = el.value;
      touch();
    });
  });
  root.querySelectorAll("[data-gc]").forEach(el => {
    const k = el.dataset.gc; el.value = obj[k];
    el.oninput = () => { obj[k] = el.value; root.querySelector(`[data-g="${k}"]`).value = el.value; touch(); };
  });
}
async function subAll(body, base, S) {
  const st = S.style;
  const blocks = [["karaoke", "karaoke", "d.nomad"], ["intro", dt("n_intro"), "d.nomad"], ["end", dt("n_end"), "d.nomad"], ["cdg", dt("n_cdg"), null], ["build", "build", null]];
  body.innerHTML = `<p class="muted">${HELP["d.nomad"]}</p>` + blocks.filter(([k]) => st[k]).map(([k, t, h]) => `<div data-blk="${k}">${genericGroup(t, st[k], h)}</div>`).join("")
    + (st.karaoke.singers ? group(dt("n_singers"), "d.singers", `<textarea id="sj" rows="10"></textarea>`) : "")
    + group(dt("n_json"), null, `<textarea id="aj" rows="24"></textarea><div class="row"><button type="button" id="aja">${dt("n_apply")}</button><span id="ajm"></span></div>`)
    + `<div class="row" style="margin-top:12px"><button type="button" class="small" id="drst">${dt("reset_default")}</button>${info("d.new")}<span id="drstm"></span></div>`;
  $("#drst").onclick = async () => {
    if (!confirm(dt("reset_default_q"))) return;
    try { await api("/api/styles/default", { method: "POST", body: { reset: true } }); $("#drstm").innerHTML = `<span class="ok">${dt("as_default_ok")}</span>`; }
    catch (e) { $("#drstm").innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
  };
  body.querySelectorAll("[data-blk]").forEach(el => bindGeneric(el, st[el.dataset.blk]));
  if ($("#sj")) {
    $("#sj").value = JSON.stringify(st.karaoke.singers, null, 2);
    $("#sj").oninput = e => { try { st.karaoke.singers = JSON.parse(e.target.value); touch(); } catch (err) {} };
  }
  $("#aj").value = JSON.stringify(st, null, 2);
  $("#aja").onclick = () => {
    try { const j = JSON.parse($("#aj").value); if (!j.karaoke) throw 0; S.style = j; touch(); PANES.subs($("#pane"), base); }
    catch (e) { $("#ajm").innerHTML = `<span class="bad">${dt("n_bad")}</span>`; }
  };
  body.querySelectorAll("details.group").forEach(d => liveSummary(d.parentElement));
}
