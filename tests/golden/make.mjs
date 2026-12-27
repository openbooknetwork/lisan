// node tests/golden/make.mjs <history's main checkout>
// Run once, before the Node prototype is deleted: it runs the prototype's pure functions over the inputs below and
// writes each input with its answer beside this file. tests/test_golden.py replays them, so the Python port is held
// against what the prototype really answered and not against a reading of its code. It reads the checkout and writes
// here alone. The inputs are those of the prototype's own tests, with a few that JavaScript and Python count apart.
import fs from 'fs';
import path from 'path';
import { fileURLToPath, pathToFileURL } from 'url';

const history = process.argv[2];
if (!history) { console.error('usage: node tests/golden/make.mjs <history checkout>'); process.exit(1); }
const from = name => import(pathToFileURL(path.resolve(history, 'scripts/translate', name)).href);
const links = await from('links.mjs'), text = await from('text.mjs'), budget = await from('budget.mjs');
const cloudflare = await from('cloudflare.mjs'), models = await from('models.mjs'), languages = await from('languages.mjs');
const here = path.dirname(fileURLToPath(import.meta.url));
const write = (name, cases) => fs.writeFileSync(path.join(here, name), JSON.stringify(cases, null, 1) + '\n');

const EN = 'The invaders take [Longwy](@valmy-longwy) on 23 August and [Verdun](@valmy-verdun) on 2 September.';
const PLAIN = 'Kellermann marches the Army of the Centre from Metz, widely regarded as the best in Europe.';
const TWICE = 'From [Paris](@x) to Lyon and back to [Paris](@x).';
const WRAPPED = 'General [Martín Perfecto de\nCos](@alamo-the-first-rush-cos) leads the first column, and Colonel [José María\nRomero](@alamo-the-first-rush-romero) the third.';
// [English, answer, language]
const PAIRS = [
  [EN, 'Ils prennent [Longwy](@valmy-longwy) et [Verdun](@valmy-verdun) par l’[Argonne](@argonne).', 'fr'],
  [EN, '[布伦瑞克](@id)的军队占领[隆维](@valmy-longwy)和[凡尔登](@valmy-verdun)。', 'zh-CN'],
  [PLAIN, 'dianggap sebagai yang terbaik di [Eropa](@).', 'id'],
  [PLAIN, 'mit der [Armée du Centre](@valmy-dumouriez-77b2a3) von Metz', 'de'],
  [PLAIN, 'la migliore d’[Europa](@valmy-longwy).', 'it'],
  [EN, 'আক্রমণকারীরা [লংউই](@valmy-longwy) এবং [ভারদুন](@valmy-verdুন) দখল করে।', 'bn'],
  [EN, 'из [армии Конде](@valmy-longwy). Захватчики берут [Лонгви](@valmy-longwy) и [Верден](@valmy-verdun).', 'ru'],
  [EN, '[Армії Конде](@valmy-longwy) [Лонгві](@valmy-longwy) [Верден](@valmy-verdun) [Аргонн](@valmy-longwy)', 'uk'],
  [EN, '[Longwy’yi](@valmy-longwy) ve [Verdun’u](@valmy-verdun) alır. [Verdun](@valmy-verdun)’un düşüşü', 'tr'],
  [EN, 'берут [Лонгви](@valmy-longwy) и [Верден](@valmy-verdun). Падение [Верден](@valmy-verdun)', 'ru'],
  [EN, '침략자들은 8월 23일 롱위를 점령하고 9월 2일 베르됭을 점령한다.', 'ko'],
  [EN, 'আক্রমণকারীরা ২৩ আগস্ট [লংউই](@valmy-longwy) ও ২২ সেপ্টেম্বর ভার্দুনকে গ্রহণ করে', 'bn'],
  [TWICE, 'De [Paris](@x) à Lyon et retour à Paris.', 'fr'],
  [TWICE, 'De Paris à Lyon et retour à Paris.', 'fr'],
  [TWICE, '[Paris](@x), [Paris](@x), [Paris](@x).', 'fr'],
  [EN, 'берут [Лонгви](@valmy-longwy) и [Верден](@valmy-verdun) и движутся к [Парижу] через перевалы', 'ru'],
  [EN, '[Longwy] (@valmy-longwy) と［ヴェルダン］（@valmy-verdun）', 'ja'],
  [EN, 'Longwy(@valmy-longwy) and [Verdun](@valmy-verdun)', 'de'],
  ['[b](@x)', '[a [b](@x)', null],
  ['[b](@x)', '[](@x)', null],
  ['A [sic] word and [b](@x).', 'Un mot [sic] et [b](@x).', 'fr'],
  ['The judge of [b](@x).', '[b](@x) [kadısı](#kadi).', 'tr'],
  ['The [judge](#kadi) of [b](@x).', '[b](@x) kadısı.', 'tr'],
  [PLAIN, 'Kellermann marcha con el Ejército del Centro desde Metz.\n\n@image \n\nSe corrige a: \nKellermann marcha', 'es'],
  [PLAIN, 'دوموریه برنامه‌اش را رها می‌کند.  \n  \nکلرمان ارتش مرکز را از متس به راه می‌اندازد.', 'fa'],
  ['@image valmy-vernet-751360', '@image valmy-vernet-751360', null],
  ['@image a-1', '[x](@a-1)', null],
  ['@image a-1', '  @image a-1\u00a0', null],
  [EN, '侵略軍は8月23日に[Longwy](@valmy-longwy)を、9月2日に[Verdun](@valmy-verdun)を占領し', 'ja'],
  [EN, 'Sie nehmen [Longwy](@valmy-longwy) und [Verdun](@valmy-verdun).', 'de'],
  [EN, '[ロンウィ](@valmy-longwy)と[ヴェルダン](@valmy-verdun)', 'ja'],
  [EN, '[Longwy 1792](@valmy-longwy) и [Верден](@valmy-verdun)', 'ru'],
  [EN, '[1792](@valmy-longwy) и [Verdun-Верден](@valmy-verdun)', 'ru'],
  [EN, '[Longwy](@valmy-longwy), [Verdun](@valmy-verdun), [Argonne](@argonne)', null],
  [EN, 'Tomam Longwy e [Verdun](@valmy-verdun).', 'pt'],
  ['They take [the [old] fort](@fort) at dawn.', 'Tomam [o forte](@fort) ao amanhecer.', 'pt'],
  [EN, 'Ils prennent [Longwy](@valmy-longwy et puis [Verdun](@valmy-verdun).', 'fr'],
  [EN, '[Longwy](@valmy-longwy [Verdun](@valmy-verdun)', null],
  [PLAIN, 'la migliore d’[Europa] (@europe).', 'it'],
  [PLAIN, 'Ils prennent [le [Metz](@metz) fort](@fort).', 'fr'],
  [WRAPPED, WRAPPED, null],
  [WRAPPED, WRAPPED.replace(/\n/g, ' '), 'es'],
  [WRAPPED, 'El general [Martín Perfecto de Cos](@alamo-the-first-rush-cos) dirige la primera columna.', 'es'],
  ['[a\n\nb](@x)', '[a\n\nb](@x)', null],
  ['[a](@x)', '[b](@x)', null],
  ['[a](@x)', 'b', null],
  ['They took 896 captured.', 'Aldılar: [896 esir](@trenton-surrender-prisoners).', 'tr'],
  ['A [word](@id-1) here.', 'Una [palabra](＠id-1) aquí y [otra] ( @id-1 ).', 'es'],
  ['A [word](@id-1) here.', 'Mail me at a@b.c, see (@id-1) or （＠id-1）, and ] stray [.', 'es'],
  ['Write to x@y.z about [it](@topic).', 'Schreib an x@y.z über [es](@topic) und [mehr](@y.z).', 'de'],
  ['A [word](@id-1) here.', 'An emoji 😀 in [the 😀 word](@id-1)\u2028and a [tab\ttext](@id-1\t).', 'fr'],
  ['Plain text.', '[x](@a)[y](@b) [z]( @c) [w](@d e)', null],
  ['Plain text.', '', null],
];
// [English text, translated text, language]: whole texts, for the two checks that read one
const TEXTS = [
  [`${EN}\n\n@image a-1\n\n${PLAIN}`, 'Tomam Longwy e [Verdun](@valmy-verdun).\n\n@image a-1\n\nA melhor da [Europa](@valmy-longwy).', 'pt'],
  [`${EN}\n\n@image a-1\n\n${PLAIN}`, 'Tomam Longwy e [Verdun](@valmy-verdun).\n\n@image a-1\n\nA melhor.\n\nDa Europa.', 'pt'],
  [`${EN}\n\n${PLAIN}`, 'Tomam Longwy e [Verdun](@valmy-verdun).\n\nDe [Longwy](@valmy-longwy), a melhor da Europa.', 'pt'],
  [`${EN}\n\n${PLAIN}`, 'Tomam Longwy e [Verdun](@valmy-verdun).\n\nA melhor da Europa.', 'pt'],
  [`${EN}\n\n${PLAIN}`, 'Tomam [Longwy](@valmy-longwy) e [Verdun](@valmy-verdun).', 'pt'],
  ['@image a-1\n\ntext', '[x](@a-1)\n\ntext', null],
  ['@image a-1\n\ntext', '@image a-1\n\ntexto', null],
  ['They took 896 captured.', 'Aldılar: [896 esir](@trenton-surrender-prisoners).', 'tr'],
  [`${EN}\n\n${PLAIN}`, '侵略軍は[Longwy](@valmy-longwy)を。\n\n[ヴェルダン](@valmy-verdun)を占領し', 'ja'],
  [`${WRAPPED}\n\n${TWICE}`, `${WRAPPED.replace(/\n/g, ' ')}\n \t\n${TWICE}`, 'es'],
  [`${TWICE}\n\n${TWICE}`, 'De [Paris](@x) à [Paris](@x) et [Paris](@x).\n\nRetour à [Paris](@x).', 'fr'],
];
// [English, first answer, answer of the retry, the language's name, language]
const RETRIES = [
  [EN, 'Tomam Longwy e [Verdun](@valmy-verdun).', 'Tomam [Longwy](@valmy-longwy) e [Verdun](@valmy-verdun).', 'Portuguese', 'pt'],
  [EN, 'Tomam Longwy e [Verdun](@valmy-verdun).', 'Tomam [Longwy](@valmy-longwy) e Verdun.', 'Portuguese', 'pt'],
  ['They take [Longwy](@valmy-longwy). They take [Verdun](@valmy-verdun).', 'Tomam Longwy. Tomam [Verdun](@valmy-verdun).', 'Tomam [Longwy](@valmy-longwy) e [Verdun](@valmy-verdun).', 'Portuguese', 'pt'],
  ['From [Paris](@x) to Lyon and back to [Paris](@x) [sic].', 'x', 'x', 'French', null],
  [PLAIN, 'a\n\nb', 'x', 'French', null],
  ['Block two takes [Metz](@metz) at dawn after a long march in the rain.', 'O bloco dois toma Metz ao amanhecer depois de uma longa marcha na chuva.', '[Metz](@metz).', 'Portuguese', null],
  ['Block two takes [Metz](@metz) at dawn after a long march in the rain.', 'O bloco dois toma Metz ao amanhecer depois de uma longa marcha na chuva.', 'O bloco dois toma [Metz](@metz) ao amanhecer depois de uma longa marcha.', 'Portuguese', null],
  ['He took [Metz](@metz) 😀.', 'เขายึดเมตซ์ 😀😀😀😀😀😀😀😀', 'เขา[เมตซ์](@metz) 😀😀😀😀', 'Thai', 'th'],
  [WRAPPED, 'El general Cos dirige.', WRAPPED.replace(/\n/g, ' '), 'Spanish', 'es'],
];

write('links.json', {
  pairs: PAIRS.map(([english, answer, lang]) => ({
    english, answer, lang,
    looseLinks: links.looseLinks(answer),
    settle: links.settle(english, answer, { lang }),
    checkBlock: links.checkBlock(english, answer, { lang }),
    repairLinks: links.repairLinks(english, answer),
    said: [...links.settle(english, answer, { lang }).faults, ...links.settle(english, answer, { lang }).notes, ...links.settle(english, answer, { lang }).repairs].map(links.say),
  })),
  texts: TEXTS.map(([english, answer, lang]) => ({
    english, answer, lang,
    checkDraft: links.checkDraft(english, answer, { lang }),
    checkPage: links.checkPage(english, answer, { lang }),
  })),
  retries: await Promise.all(RETRIES.map(async ([english, first, second, language, lang]) => {
    let note = null;
    const { usage, ...kept } = await links.retryBlock(english, links.settle(english, first, { lang }), { lang, language, again: async n => { note = n; return { text: second, usage: null }; } });
    return { english, first, second, language, lang, note, kept };
  })),
});

const SENTENCES = [
  ['One two. Three four. Five.', 'Um dois. Três quatro.'], ['One two. Three four. Five.', 'Um dois. Três quatro. Cinco.'],
  ['One. Two.', 'หนึ่ง สอง'], ['One. Two! Three?', '一。二！三？'], ['One. Two.', '一。'], ['One. Two.', 'いち。に。'],
  ['He said "Stop." Then he left.', 'Er sagte „Halt.“ Dann ging er'], ['Wait… what? Yes.', 'Warte… was?'],
  ['Take [Metz.](@metz) Then rest.', 'Toma [Metz.](@metz) Descansa'], ['One. Two.', 'एक। दो।'], ['One. Two.', 'ایک۔'],
  ['One. Two.', 'Մեկ։ Երկու։'], ['v1.2 is out. Go.', 'v1.2 est sorti'], ['One.\u00a0Two.', 'Un.\u00a0Deux.'],
  ['One. Two. Three.', '😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀😀a long line with no end mark and more than forty units'],
  ...PAIRS.map(([english, answer]) => [english, answer]),
];
const CLEAN = ['<think>hm</think>Olá.', '  "Olá."  ', '“Olá.”', '«Olá.»', '「こんにちは」', '"a" and "b"', '<page>\nOlá.\n</page>', '```\nOlá.\n```', '```markdown\nOlá.\n\nTchau.\n```',
  '<think>one\ntwo</think>\n<page>"Olá."</page>', '"', '""', 'Olá.\u00a0\ufeff', '\u2028Olá.\u2029', '```\nOlá.```', 'Olá.', '<think>a</think>b<think>c</think>d', '“Olá” e “tchau”'];
const CHUNKS = [['One two. Three four. Five.', 12], ['Short.', 500], ['One two! Three four? Five… Six.', 10], ['A sentence that is far too long to fit. B.', 5], ['😀😀😀😀. 😀😀😀😀. 😀😀.', 12], ['One.\nTwo.\u00a0Three.', 6], ['', 3]];
write('text.json', {
  sentenceFaults: SENTENCES.map(([source, translated]) => ({ source, translated, answer: text.sentenceFaults(source, translated) })),
  clean: CLEAN.map(answer => ({ answer, cleaned: text.clean(answer) })),
  chunksOf: CHUNKS.map(([block, size]) => ({ block, size, answer: text.chunksOf(block, size) })),
  isCopied: ['@image a-1', '@image\ta', '@imagea', ' @image a', '@image', '@image\u00a0a'].map(block => ({ block, answer: text.isCopied(block) })),
});

const CHAT = Object.entries(models.MODELS).filter(([, m]) => m.shape === 'B').map(([alias]) => alias);
const INPUTS = [{ text: 'x'.repeat(400), system: 'y'.repeat(400) }, { text: 'short', system: 's' }, { text: '<page>\nağaç 😀 木\n</page>', system: 'Rules: ağaç 😀' }, { text: '😀'.repeat(200), system: '' }];
const TOKENS = ['abcdefgh', 'abcde', 'ağaç', '', '😀', 'a😀b木', 'x'.repeat(401), 'été à Paris\n'];
const attempt = f => { try { return { answer: f() }; } catch (e) { return { error: e.message }; } };
write('call.json', {
  tokensIn: TOKENS.map(text => ({ text, answer: budget.tokensIn(text) })),
  requests: CHAT.flatMap(alias => INPUTS.map(input => {
    const model = models.resolveModel(alias), body = cloudflare.requestBody(model, { ...input, target: 'Turkish' });
    return { alias, input, body, ceiling: model.neurons ? budget.ceiling(model, body) : null };
  })),
  costOf: [{ input: 1000, output: 1000, neurons: 7.5 }, { input: 1000, output: 1000, neurons: null }, { input: 120, output: 20, neurons: 0 }].map(usage => ({ usage, answer: budget.costOf(models.resolveModel('gemma-4'), usage) })),
  languageFor: [...Object.keys({ tr: 1, ar: 1, bn: 1, de: 1, es: 1, fa: 1, fr: 1, hi: 1, id: 1, it: 1, ja: 1, ko: 1, pl: 1, pt: 1, ru: 1, th: 1, uk: 1, ur: 1, vi: 1, 'zh-CN': 1, 'zh-TW': 1 }), 'xx', 'en', 'zh']
    .map(lang => ({ lang, ...attempt(() => languages.languageFor(lang, 'B')), heading: languages.headingOf(lang), latin: languages.usesLatin(lang) })),
  resolveModel: [...CHAT, ...CHAT.map(alias => models.MODELS[alias].id), 'nope', '@cf/new/model'].map(name => {
    const got = attempt(() => models.resolveModel(name));
    return { name, error: got.error ?? null, model: got.answer ? { alias: got.answer.alias, id: got.answer.id, chunk: got.answer.chunk, neurons: got.answer.neurons, params: got.answer.params ?? {} } : null };
  }),
  num: [0, 9930, 96.44, 96.45, 10000, 31566, 0.05, 0.04, 1234567.89, 2.25, 26].map(n => ({ n, answer: budget.num(n) })),
  raiseLine: [10000, 500, 15000, 32000, 10001].map(limit => ({ limit, answer: budget.raiseLine(limit) })),
});
console.log('written: links.json, text.json, call.json');
