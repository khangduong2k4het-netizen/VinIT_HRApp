// Weight arithmetic of a criteria version (src/lib/criteriaWeights.ts).
const test = require('node:test');
const assert = require('node:assert/strict');
const { loadTs } = require('./helpers/source.cjs');

const w = loadTs('src/lib/criteriaWeights.ts');
const crit = (id, category, weight) => ({ criterion_id: id, category, weight_in_group: weight });

test('distributeWeights splits a group into shares that add up to exactly 100', () => {
  const group = [crit('a', 'MUST_HAVE', 1), crit('b', 'MUST_HAVE', 1), crit('c', 'MUST_HAVE', 1)];
  const equal = w.distributeWeights(group, 'equal');
  assert.equal(Object.values(equal).map(Number).reduce((s, v) => s + v, 0).toFixed(2), '100.00');
  assert.deepEqual(Object.keys(equal), ['a', 'b', 'c']);

  const scaled = w.distributeWeights([crit('a', 'MUST_HAVE', 30), crit('b', 'MUST_HAVE', 10)], 'proportional');
  assert.deepEqual(scaled, { a: '75.00', b: '25.00' });
  // No usable weights: fall back to equal shares.
  assert.deepEqual(w.distributeWeights([crit('a', 'MUST_HAVE', 0), crit('b', 'MUST_HAVE', 0)], 'proportional'), { a: '50.00', b: '50.00' });
});

test('groupsAddUp needs a MUST_HAVE criterion and every non-empty group at 100', () => {
  assert.equal(w.groupsAddUp([]), false);
  assert.equal(w.groupsAddUp([crit('a', 'MUST_HAVE', 60), crit('b', 'MUST_HAVE', 40)]), true);
  assert.equal(w.groupsAddUp([crit('a', 'MUST_HAVE', 100), crit('b', 'NICE_TO_HAVE', 50)]), false);
  assert.equal(w.groupsAddUp([crit('a', 'NICE_TO_HAVE', 100)]), false);
});

test('draftWeightsValid rejects values that are not percentages', () => {
  const criteria = [crit('a', 'MUST_HAVE', 50), crit('b', 'MUST_HAVE', 50)];
  assert.equal(w.draftWeightsValid(criteria, { a: '50', b: '50' }), true);
  assert.equal(w.draftWeightsValid(criteria, { a: '50.001', b: '49.999' }), false);
  assert.equal(w.draftWeightsValid(criteria, { a: '', b: '100' }), false);
});

test('a criterion share of the total score follows the group weights', () => {
  const criteria = [crit('a', 'MUST_HAVE', 3), crit('b', 'MUST_HAVE', 1), crit('c', 'NICE_TO_HAVE', 100)];
  const version = { criteria, mandatory_weight_total: 80, nice_to_have_weight_total: 20 };
  assert.equal(w.criterionShare(criteria, criteria[0]), 75);
  assert.equal(w.criterionEffectiveWeight(version, criteria[0]), 60);
  assert.equal(w.criterionEffectiveWeight(version, criteria[2]), 20);
  assert.equal(w.formatPercent(33.3333), '33.33');
});
