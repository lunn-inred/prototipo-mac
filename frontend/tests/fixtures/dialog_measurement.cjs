// Executa o medidor real com relógio e DOM controlados, sem navegador ou dados reais.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {script, scenario} = JSON.parse(fs.readFileSync(0, 'utf8'));
const isPage = scenario.startsWith('page-');
let resized, pending;
const sent = [];
const view = {innerWidth: 1440, innerHeight: 900,
    addEventListener(name, callback) {assert.equal(name, 'resize'); resized = callback;},
    removeEventListener() {resized = null;}};
const parentElement = {ownerDocument: {defaultView: view,
    querySelector: () => scenario === 'page-dialog' ? {} : null}};
global.setTimeout = callback => {pending = callback; return 1;};
global.clearTimeout = () => {pending = null;};
const render = new Function(script.replace('export default function', 'return function'))();
const cleanup = render({parentElement, data: {reported: {height: 900, width: 1440}}, setStateValue(name, value) {
    assert.equal(name, isPage ? 'viewport' : 'size');
    sent.push(value);
}});
assert.equal(sent.length, 0, 'A abertura não deve depender de uma notificação de tamanho');
resized(); if (!isPage) pending();
assert.equal(sent.length, 0, 'Eventos sem mudança da janela não devem provocar reruns');
if (scenario === 'resize' || scenario === 'page-known') {
    view.innerWidth = 1024;
    view.innerHeight = 720;
    resized(); if (!isPage) pending();
    assert.equal(sent.length, 1);
    assert.deepEqual(sent[0], {width: 1024, height: 720});
}
cleanup();
assert.equal(resized, null);
console.log(JSON.stringify({scenario, notifications: sent.length}));
