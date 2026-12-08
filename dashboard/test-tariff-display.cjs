const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/testnet.js','utf8').split('function paintTestnet(){')[0];
const ctx=vm.createContext({Intl,Date});vm.runInContext(source+';this.precise=feePrecise;',ctx);
assert.equal(ctx.precise('0'),'0');assert.equal(ctx.precise('1000000000000000000'),'1');assert.equal(ctx.precise('999999999999999999999999999999'),'999,999,999,999.999999999999999999');
for(const value of [null,undefined,'bad','-1'])assert.equal(ctx.precise(value),'—');
const html=fs.readFileSync(__dirname+'/index.html','utf8'),ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(x=>x[1]);
assert.equal(ids.length,new Set(ids).size,'unique dynamic field IDs');
for(const id of ['offer-minimum','offer-loss','offer-limit','offer-vouchers','offer-decision'])assert.ok(ids.includes(id));
console.log('Exact voucher offer display and unique IDs passed.');
