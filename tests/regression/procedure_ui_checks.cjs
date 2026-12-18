const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function node() {
    return {
        elements: [{}],
        addEventListener() {},
        reset() {},
        append() {},
        replaceChildren() {},
    };
}

const elements = new Map();
const get = id => {
    if (!elements.has(id)) elements.set(id, node());
    return elements.get(id);
};
const actions = ['verify', 'reuse', 'review', 'suspend_source'].map(name => {
    const button = get('procedure-' + name.replace('_', '-'));
    button.dataset = {procedureAction: name};
    return button;
});
const window = {};
const document = {getElementById: get, querySelectorAll: () => actions, createElement: node};
vm.runInNewContext(fs.readFileSync('assets/web/experience_lab_ui.js', 'utf8'), {window, document});

const study = {
    name: 'Aster-test', status: 'proposed', plan: null, candidates: [{}, {}, {}], formation: [],
    question: {measure_intermediate: true, values: {initial: 300, amount: 10, rate: 25}},
};
window.receiveProcedureExperiment({study});
assert.match(get('procedure-summary').textContent, /Serve una nuova osservazione/);
assert.equal(get('procedure-verify').disabled, false);
assert.equal(get('procedure-form').hidden, true);

window.receiveProcedureExperiment({study: {...study, status: 'active',
    plan: {fixed: 'subtract', percent: 'add', order: 'fixed_then_current'}}});
assert.match(get('procedure-summary').textContent, /quantità rimasta/);
assert.equal(get('procedure-form').hidden, false);

window.receiveProcedureExperiment({study: {...study, status: 'suspended'}});
assert.match(get('procedure-summary').textContent, /Procedura sospesa/);
assert.equal(get('procedure-form').hidden, true);
assert.equal(get('procedure-review').hidden, true);

const composition = {...study, name: 'Orion-test', family: 'composition', status: 'active',
    source: {name: 'Aster-test', revision: 1},
    plan: {dependency: {name: 'Aster-test', revision: 1}, comparison: 'below', threshold: 80, conditional: 'add'}};
window.receiveProcedureExperiment({study: composition});
assert.match(get('procedure-summary').textContent, /Aster-test/);
assert.equal(get('procedure-conditional-rate').disabled, false);
assert.equal(get('procedure-suspend-source').hidden, false);
assert.equal(get('procedure-review').hidden, true);

window.receiveProcedureExperiment({study: {...composition, status: 'blocked_dependency'}});
assert.match(get('procedure-summary').textContent, /Orion è bloccato/);
assert.equal(get('procedure-form').hidden, true);
assert.equal(get('procedure-suspend-source').hidden, true);
