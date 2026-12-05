// EasyPlotter block for Hydraulic_norsken: recipes and slAIdes chart payloads for the net-energy figures.
//
// Run from the repository root, after make_figures.py:
//     node docs/net_energy/easyplotter/build_block.mjs [path/to/MamasBrain1]
// On a machine where MamasBrain1's esbuild binary does not run, set ESBUILD_DIR (see below).
// Default MamasBrain1 path: ../MamasBrain1 (both folders sit in Desktop/Business).
//
// Uses the pinned MamasBrain1 code directly, no copies:
//   EasyPlotter  reproducibility/recipe.ts      createEasyPlotterRecipe, validateEasyPlotterRecipe
//   EasyPlotter  docs/reference/application-commands.json   each command's input schema (checked with Ajv)
//   EasyPlotter  features/export/slaidesChartSpec.ts   chartSpecFromPlotty, buildSlaidesChartPayload (= Copy slAIdes chart)
//   slAIdes      src/lib/easyplotterChartImport.ts      importEasyplotterChart (= what a paste runs; buildElement stubbed)
// Writes recipes/<id>.json, payloads/<id>.slaides-chart.json and block_report.json next to this file.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..', '..', '..');
const MB1 = path.resolve(process.argv[2] ?? path.join(ROOT, '..', 'MamasBrain1'));
const EP = path.join(MB1, 'easyplotter');
const SL = path.join(MB1, 'slaides');
const req = createRequire(path.join(EP, 'package.json'));
// ESBUILD_DIR: a folder whose node_modules has esbuild for this platform (MamasBrain1's is built for macOS)
const { build } = (process.env.ESBUILD_DIR ? createRequire(path.join(process.env.ESBUILD_DIR, 'package.json')) : req)('esbuild');
const Ajv = req('ajv');

async function bundle(dir, lines, name, plugins = [], alias = undefined) {
  const out = await build({
    absWorkingDir: dir,
    stdin: { contents: lines.join('\n'), resolveDir: dir, sourcefile: name, loader: 'ts' },
    bundle: true, platform: 'node', format: 'esm', target: 'node18', write: false, logLevel: 'error',
    tsconfig: path.join(dir, 'tsconfig.json'), plugins, loader: { '.css': 'empty' }, ...(alias ? { alias } : {}),
  });
  return import(`data:text/javascript;base64,${Buffer.from(out.outputFiles[0].text).toString('base64')}`);
}

const ep = await bundle(EP, [
  `export * from './src/webview/vue-app/plots/features/export/slaidesChartSpec.ts';`,
  `export * from './src/webview/vue-app/plots/reproducibility/recipe.ts';`,
], 'hn-easyplotter-entry.ts');
// slAIdes' importEasyplotterChart runs as is, with its real nativeChartSchema and elementCitationSchema.
// Only buildElement (deckOps) is stubbed: it pulls in the whole editor (TanStack Start, CSS) and only builds the
// slide element from an already validated chart. The stub returns the validated input, so tags are still checked.
const stubDeckOps = {
  name: 'stub-deckops',
  setup(b) {
    b.onResolve({ filter: /^@\/lib\/deckOps$/ }, () => ({ path: 'deckOps', namespace: 'stub' }));
    b.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
      contents: 'export function buildElement(input) { return { ...input, id: "stub-element" }; }', loader: 'js',
    }));
  },
};
const sl = await bundle(SL, [`export * from './src/lib/easyplotterChartImport.ts';`], 'hn-slaides-entry.ts', [stubDeckOps],
  // ZOD_DIR: the same zod version slAIdes pins (3.25.76), when its copy in node_modules cannot be read here
  process.env.ZOD_DIR ? { zod: path.join(process.env.ZOD_DIR, 'node_modules', 'zod') } : undefined);

const reference = JSON.parse(readFileSync(path.join(EP, 'docs/reference/application-commands.json'), 'utf8'));
const commandList = Array.isArray(reference) ? reference : (reference.commands ?? Object.values(reference));
const schemas = new Map(commandList.map((c) => [c.name, c.inputSchema]));
const ajv = new Ajv({ allErrors: true, strict: false });

function readCsv(file) {
  const [head, ...lines] = readFileSync(path.join(ROOT, file), 'utf8').trim().split('\n');
  const cols = head.split(',');
  const rows = lines.map((l) => l.split(','));
  const col = (name) => rows.map((r) => {
    const v = r[cols.indexOf(name)];
    const num = Number(v);
    return Number.isFinite(num) && v.trim() !== '' ? num : v;
  });
  return { cols, col };
}

const PALETTE = ['#1f77b4', '#d62728', '#2ca02c', '#9467bd'];
const figures = JSON.parse(readFileSync(path.join(HERE, 'figures.json'), 'utf8'));
mkdirSync(path.join(HERE, 'recipes'), { recursive: true });
mkdirSync(path.join(HERE, 'payloads'), { recursive: true });
const report = [];
let failures = 0;

for (const fig of figures) {
  const csvText = readFileSync(path.join(ROOT, fig.file));
  const fingerprint = `sha256:${createHash('sha256').update(csvText).digest('hex')}`;
  const plotType = fig.kind === 'bar' ? 'bar' : 'line';
  const commands = [];
  fig.series.forEach(([column, label], i) => {
    const seriesId = i + 1;
    if (seriesId > 1) commands.push({ name: 'plotty.series.create', input: { label } });
    commands.push({ name: 'plotty.dataset.load', input: { path: fig.file, seriesId, reader: 'auto' } });
    commands.push({ name: 'plotty.series.set-data', input: { seriesId, x: fig.x, y: column } });
    commands.push({ name: 'plotty.series.set-style', input: { seriesId, label, plotType } });
  });
  const axisType = (t) => (t === 'categorical' ? 'categorical' : t === 'log' ? 'log' : 'linear');
  commands.push({ name: 'plotty.plot.set-axis', input: { axis: 'x', type: axisType(fig.xscale) } });
  commands.push({ name: 'plotty.plot.set-axis', input: { axis: 'y', type: axisType(fig.yscale) } });
  commands.push({ name: 'plotty.plot.set-labels', input: { title: fig.title, x: fig.xlabel, y: fig.ylabel } });
  if (fig.refline !== undefined) {
    commands.push({ name: 'plotty.plot.set-reference-lines', input: { orientation: 'horizontal', positions: [fig.refline] } });
  }
  commands.push({ name: 'plotty.plot.generate', input: { reason: `Hydraulic_norsken ${fig.id}` } });
  commands.push({ name: 'plotty.export.slaides-chart', input: { delivery: 'download', fallback: 'figure' } });

  const recipe = ep.createEasyPlotterRecipe({
    title: fig.title,
    description: `${fig.note}. Source: docs/net_energy/${fig.source}.`,
    mode: 'plotty',
    sources: [{ id: 'data', uri: fig.file, fingerprint, reader: 'csv' }],
    commands,
    metadata: { project: 'Hydraulic_norsken', figure: fig.id, generator: 'docs/net_energy/easyplotter/make_figures.py' },
  });

  // 1. recipe structure, EasyPlotter's own validator
  const structural = ep.validateEasyPlotterRecipe(recipe);
  // 2. every command exists in the reference and its input matches the published schema
  const schemaIssues = [];
  for (const [i, c] of commands.entries()) {
    const schema = schemas.get(c.name);
    if (!schema) { schemaIssues.push(`commands[${i}] ${c.name}: not in application-commands.json`); continue; }
    const validate = ajv.compile(schema);
    if (!validate(c.input)) schemaIssues.push(`commands[${i}] ${c.name}: ${ajv.errorsText(validate.errors)}`);
  }

  // 3. the payload EasyPlotter's "Copy slAIdes chart" would produce for this figure
  const { col } = readCsv(fig.file);
  const isCat = fig.xscale === 'categorical';
  const labels = col(fig.x).map(String);
  // EasyPlotter stores category x values as indices into xAxis.categories
  const xs = isCat ? labels.map((_, i) => i) : col(fig.x);
  const series = fig.series.map(([column, label], i) => ({
    id: i + 1, kind: plotType, name: label, x: xs, y: col(column),
    style: { color: PALETTE[i % PALETTE.length], lineWidth: 2 },
    ...(fig.y2?.includes(column) ? { yAxisRef: 'y2' } : {}),
  }));
  const result = ep.chartSpecFromPlotty({
    series,
    title: fig.title,
    xAxis: { title: fig.xlabel, type: isCat ? 'categorical' : fig.xscale, ...(isCat ? { categories: labels } : {}) },
    yAxis: { title: fig.ylabel, type: fig.yscale },
    ...(fig.y2 ? { yAxis2: { title: fig.y2label, type: 'linear' } } : {}),
    showLegend: true, showGrid: true,
    recipeId: recipe.id,
    sceneId: `easyplotter-figure-${fig.id}`,
  });
  let payload = null; let importResult = null;
  if (result.ok) {
    payload = ep.buildSlaidesChartPayload(result);
    // 4. slAIdes reads it exactly as a paste does
    importResult = sl.importEasyplotterChart(JSON.stringify(payload));
  }
  const imported = importResult?.ok === true;
  const hashMatch = imported && importResult.origin.contentHash === payload.provenance.contentHash;
  const recipeTag = imported && importResult.element.tags?.includes(`easyplotter-recipe:${recipe.id}`);
  const ok = structural.valid && schemaIssues.length === 0 && result.ok && imported && hashMatch && recipeTag;
  if (!ok) failures += 1;

  writeFileSync(path.join(HERE, 'recipes', `${fig.id}.json`), ep.serializeEasyPlotterRecipe(recipe));
  if (payload) writeFileSync(path.join(HERE, 'payloads', `${fig.id}.slaides-chart.json`), JSON.stringify(payload, null, 1));
  const line = {
    figure: fig.id, recipeId: recipe.id,
    recipeValid: structural.valid, recipeIssues: structural.issues,
    commandSchemaIssues: schemaIssues,
    exported: result.ok, exportReason: result.ok ? null : result.reason,
    kind: result.ok ? result.spec.kind : null, rows: result.ok ? result.spec.data.length : null,
    exportWarnings: result.ok ? result.warnings : [],
    slaidesImport: importResult ? (importResult.ok ? 'ok' : `${importResult.code}: ${importResult.reason}`) : 'not run',
    contentHashMatches: hashMatch, recipeTagOnElement: recipeTag,
  };
  report.push(line);
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${fig.id}: recipe ${structural.valid ? 'valid' : 'INVALID'}, `
    + `${schemaIssues.length} command-schema issues, export ${result.ok ? `${line.kind} ${line.rows} rows` : `refused (${line.exportReason})`}, `
    + `slAIdes import ${line.slaidesImport}, hash ${hashMatch ? 'matches' : 'MISMATCH'}, recipe tag ${recipeTag ? 'present' : 'MISSING'}`);
  for (const s of [...structural.issues.map((i) => `${i.path}: ${i.message}`), ...schemaIssues]) console.log(`      ${s}`);
  for (const w of line.exportWarnings) console.log(`      export warning: ${w}`);
}

writeFileSync(path.join(HERE, 'block_report.json'), JSON.stringify({ mamasBrain1: MB1, figures: report }, null, 1));
console.log(`\n${figures.length - failures} pass, ${failures} fail`);
process.exitCode = failures ? 1 : 0;
