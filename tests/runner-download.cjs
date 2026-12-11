const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const script = fs.readFileSync(path.join(__dirname, '../server/static/runner-download.js'), 'utf8');
const {detectRunnerDevice, recommendRunnerBuild} = vm.runInNewContext(
 script + '\n({detectRunnerDevice, recommendRunnerBuild})'
);
const builds = [
 {platform:'darwin', arch:'arm64', minimum_version:'12.0'},
 {platform:'darwin', arch:'amd64', minimum_version:'12.0'},
 {platform:'linux', arch:'amd64', minimum_version:null}
];
const macUA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)';
const macChromium = (architecture, platformVersion) => ({
 userAgent:macUA, platform:'MacIntel', userAgentData:{
  platform:'macOS', getHighEntropyValues:async ()=>({architecture, platformVersion, bitness:'64'})
 }
});

(async () => {
 const intel = await detectRunnerDevice(macChromium('x86', '13.7.8'));
 assert.equal(intel.version, '13.7.8');
 assert.equal(recommendRunnerBuild(intel, builds).arch, 'amd64');

 const apple = await detectRunnerDevice(macChromium('arm', '26.0.0'));
 assert.equal(apple.version, '26');
 assert.equal(recommendRunnerBuild(apple, builds).arch, 'arm64');

 const safari = await detectRunnerDevice({userAgent:macUA, platform:'MacIntel'});
 assert.equal(safari.platform, 'darwin');
 assert.equal(safari.version, null);
 assert.equal(recommendRunnerBuild(safari, builds), null);

 assert.equal(recommendRunnerBuild(await detectRunnerDevice(macChromium('x86', '11.7.0')), builds), null);
 assert.equal(recommendRunnerBuild(await detectRunnerDevice(macChromium('x86', '12.0.0')), builds).arch, 'amd64');
 assert.equal(recommendRunnerBuild(await detectRunnerDevice({platform:'Linux x86_64'}), builds).arch, 'amd64');
 assert.equal(recommendRunnerBuild(await detectRunnerDevice({platform:'Linux aarch64'}), builds), null);
 assert.equal((await detectRunnerDevice({userAgent:macUA, platform:'MacIntel', maxTouchPoints:5})).unsupported, true);

 const windows = await detectRunnerDevice({userAgentData:{
  platform:'Windows', getHighEntropyValues:async ()=>({architecture:'arm', bitness:'64', platformVersion:'15.0.0'})
 }});
 assert.equal(windows.version, '11 或更新版本');
 assert.equal(windows.arch, 'arm64');
 assert.equal(recommendRunnerBuild(windows, builds), null);
 console.log('PASS: Intel Mac, Apple silicon, Safari fallback, macOS floor, Linux, iPad, and unavailable Windows build');
})().catch(error=>{console.error(error);process.exitCode=1;});
