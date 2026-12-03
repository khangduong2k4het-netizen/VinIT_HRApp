const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');

function loadTypeScriptModule(relativePath) {
  const filename = path.join(__dirname, '..', relativePath);
  const output = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
    fileName: filename,
  }).outputText;
  const loaded = { exports: {} };
  new Function('module', 'exports', 'require', output)(loaded, loaded.exports, require);
  return loaded.exports;
}

const wq = loadTypeScriptModule('src/lib/workQueueFilters.ts');

const item = (id, type, priority, position, extra = {}) => ({
  item_id: id, type, priority, position_id: position, position_code: `REQ-${position}`,
  position_title: extra.title || 'Kỹ sư Backend', position_status: extra.status || 'OPEN', count: 1,
  target: { pathname: `/positions/${position}` },
});

const items = [
  item('1', 'NEEDS_VERIFICATION', 'HIGH', 'A'),
  item('2', 'NEEDS_VERIFICATION', 'HIGH', 'B', { title: 'Data Analyst' }),
  item('3', 'CRITERIA_PENDING_HM', 'HIGH', 'C', { title: 'Giảng viên Toán' }),
  item('4', 'FILE_REVIEW', 'MEDIUM', 'A'),
  item('5', 'DUPLICATE_PENDING', 'MEDIUM', 'D', { status: 'CLOSED' }),
  item('6', 'SHARE_WITHOUT_FEEDBACK', 'LOW', 'B', { title: 'Data Analyst' }),
  item('7', 'POSSIBLE_MISMATCH', 'MEDIUM', 'E', { status: 'PAUSED' }),
];
const ids = list => list.map(entry => entry.item_id);
const filter = changes => ({ ...wq.EMPTY_FILTER, ...changes });

test('closed positions are hidden by default and shown on request; paused ones stay', () => {
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({}))), ['1', '2', '3', '4', '6', '7']);
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({ includeClosed: true }))), ['1', '2', '3', '4', '5', '6', '7']);
});

test('every work type belongs to exactly one group', () => {
  const types = ['POSITION_SETUP', 'CRITERIA_PENDING_HR', 'CRITERIA_PENDING_HM', 'FILE_REVIEW', 'PROCESSING',
    'NEEDS_VERIFICATION', 'DUPLICATE_PENDING', 'POSSIBLE_MISMATCH', 'NOT_ASSESSED', 'SHARE_WITHOUT_FEEDBACK',
    'JD_EDITED_BY_LEAD', 'JD_CHANGE_REQUESTED'];
  const grouped = wq.WORK_GROUPS.flatMap(group => group.types);
  assert.deepEqual([...grouped].sort(), [...types].sort());
  for (const type of types) assert.ok(wq.groupOf(type));
});

test('type, priority and search filters combine', () => {
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({ groups: ['VERIFICATION'] }))), ['1', '2']);
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({ groups: ['CRITERIA', 'FILES'] }))), ['3', '4']);
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({ priorities: ['MEDIUM', 'LOW'] }))), ['4', '6', '7']);
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({ groups: ['VERIFICATION'], priorities: ['MEDIUM'] }))), []);
  // Search ignores accents and case, and matches the code or the title.
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({ q: 'giang vien' }))), ['3']);
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({ q: 'req-b' }))), ['2', '6']);
  assert.deepEqual(ids(wq.filterWorkQueue(items, filter({ q: 'data analyst', groups: ['SHORTLIST'] }))), ['6']);
});

test('chip counts follow the other filters but not the selected groups', () => {
  const counts = wq.countByGroup(items, filter({ groups: ['VERIFICATION'], priorities: ['HIGH'] }));
  assert.equal(counts.VERIFICATION, 2);
  assert.equal(counts.CRITERIA, 1);
  assert.equal(counts.FILES, 0);
  assert.equal(counts.DUPLICATE, 0); // only on a closed position
  assert.equal(wq.countByGroup(items, filter({ includeClosed: true })).DUPLICATE, 1);
});

test('JD flags set by HR Lead form their own group', () => {
  const flagged = [...items, item('8', 'JD_CHANGE_REQUESTED', 'HIGH', 'A'), item('9', 'JD_EDITED_BY_LEAD', 'MEDIUM', 'C', { title: 'Giảng viên Toán' })];
  assert.deepEqual(ids(wq.filterWorkQueue(flagged, filter({ groups: ['JD'] }))), ['8', '9']);
  assert.equal(wq.countByGroup(flagged, filter({})).JD, 2);
  assert.equal(wq.WORK_GROUPS[0].id, 'JD'); // shown first: the owner should not miss it
  assert.deepEqual(wq.parseWorkQueueFilter(new URLSearchParams('type=jd')).groups, ['JD']);
});

test('the filter round-trips through the URL and ignores unknown values', () => {
  const value = filter({ q: 'Kỹ sư', groups: ['FILES', 'CRITERIA'], priorities: ['LOW', 'HIGH'], includeClosed: true, byPosition: true });
  const query = wq.serializeWorkQueueFilter(value);
  assert.equal(query, 'q=K%E1%BB%B9+s%C6%B0&type=CRITERIA%2CFILES&priority=HIGH%2CLOW&closed=1&view=position');
  assert.deepEqual(wq.parseWorkQueueFilter(new URLSearchParams(query)),
    { q: 'Kỹ sư', groups: ['CRITERIA', 'FILES'], priorities: ['HIGH', 'LOW'], includeClosed: true, byPosition: true });
  assert.equal(wq.serializeWorkQueueFilter(wq.EMPTY_FILTER), '');
  assert.deepEqual(wq.parseWorkQueueFilter(new URLSearchParams('type=BOGUS,files&priority=urgent')), filter({ groups: ['FILES'] }));
  assert.equal(wq.isFiltering(filter({ byPosition: true })), false);
  assert.equal(wq.isFiltering(filter({ q: ' x ' })), true);
});

test('grouping by position puts the most urgent position first and keeps item order', () => {
  const blocks = wq.groupByPosition(wq.filterWorkQueue(items, filter({})));
  assert.deepEqual(blocks.map(block => block.position_id), ['A', 'B', 'C', 'E']);
  assert.deepEqual(blocks.map(block => block.priority), ['HIGH', 'HIGH', 'HIGH', 'MEDIUM']);
  assert.deepEqual(ids(blocks[0].items), ['1', '4']);
  assert.deepEqual(ids(blocks[1].items), ['2', '6']);
});
