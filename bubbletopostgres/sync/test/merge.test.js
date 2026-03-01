import test from 'node:test';
import assert from 'node:assert/strict';
import { merge3 } from '../src/merge.js';

const fields = [
  { pg: 'status', owner: 'bubble' },
  { pg: 'tracking_note', owner: 'postgres' },
  { pg: 'customer_name', owner: null },
];
const base = { status: 'Processing', tracking_note: null, customer_name: 'Asha' };

test('no change on either side -> nothing to do (this is what stops the echo loop)', () => {
  const r = merge3({ base, pg: { ...base }, bubble: { ...base }, fields });
  assert.deepEqual(r.toPg, {});
  assert.deepEqual(r.toBubble, {});
  assert.equal(r.conflicts.length, 0);
});

test('after a change is copied across, the next cycle sees nothing new', () => {
  const first = merge3({ base, pg: { ...base }, bubble: { ...base, status: 'Shipped' }, fields });
  assert.deepEqual(first.toPg, { status: 'Shipped' });
  const second = merge3({
    base: first.nextBase,
    pg: { ...base, status: 'Shipped' },
    bubble: { ...base, status: 'Shipped' },
    fields,
  });
  assert.deepEqual(second.toPg, {});
  assert.deepEqual(second.toBubble, {});
});

test('only Postgres changed -> push to Bubble', () => {
  const r = merge3({ base, pg: { ...base, customer_name: 'Asha K' }, bubble: { ...base }, fields });
  assert.deepEqual(r.toBubble, { customer_name: 'Asha K' });
});

test('both changed an owned field -> owner wins, recorded as auto-resolved', () => {
  const r = merge3({
    base,
    pg: { ...base, status: 'Cancelled' },
    bubble: { ...base, status: 'Delivered' },
    fields,
  });
  assert.deepEqual(r.toPg, { status: 'Delivered' }); 
  assert.equal(r.ownerWins.length, 1);
  assert.equal(r.conflicts.length, 0);
});

test('both changed an unowned field -> real conflict, nothing applied', () => {
  const r = merge3({
    base,
    pg: { ...base, customer_name: 'A' },
    bubble: { ...base, customer_name: 'B' },
    fields,
  });
  assert.equal(r.conflicts.length, 1);
  assert.deepEqual(r.toPg, {});
  assert.deepEqual(r.toBubble, {});
  assert.equal(r.nextBase.customer_name, 'Asha'); 
});

test('first time seen on both sides with different values -> conflict (or owner)', () => {
  const r = merge3({
    base: null,
    pg: { status: 'A', tracking_note: 'x', customer_name: 'P' },
    bubble: { status: 'B', tracking_note: 'y', customer_name: 'Q' },
    fields,
  });
  assert.deepEqual(r.toPg, { status: 'B' });
  assert.deepEqual(r.toBubble, { tracking_note: 'x' });
  assert.equal(r.conflicts.length, 1);
});

test('null and empty string are treated as the same value', () => {
  const r = merge3({ base, pg: { ...base, tracking_note: '' }, bubble: { ...base }, fields });
  assert.deepEqual(r.toBubble, {});
});
