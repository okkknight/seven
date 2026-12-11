const runnerPlatformNames = {darwin:'macOS', linux:'Linux', windows:'Windows'};

async function detectRunnerDevice(browser) {
 const agent = browser.userAgent || '';
 const platformHint = browser.userAgentData?.platform || browser.platform || agent;
 if (browser.userAgentData?.mobile || /Android|iPhone|iPad|CrOS/i.test(agent) ||
     (/Mac/i.test(platformHint) && browser.maxTouchPoints > 1)) {
  return {unsupported:true};
 }
 const platform = /Mac/i.test(platformHint) ? 'darwin' : /Win/i.test(platformHint) ? 'windows' :
  /Linux/i.test(platformHint) ? 'linux' : null;
 if (!platform) return {};

 let hints;
 try {
  hints = await browser.userAgentData?.getHighEntropyValues(['architecture','bitness','platformVersion']);
 } catch (_) {
  // The browser may limit the available client hints.
 }

 let arch;
 if (hints?.bitness === '64') {
  if (hints.architecture === 'arm') arch = 'arm64';
  if (hints.architecture === 'x86') arch = 'amd64';
 } else if (platform === 'linux' && !hints?.bitness) {
  const linuxIdentity = (browser.platform || '') + ' ' + agent;
  if (/aarch64|arm64/i.test(linuxIdentity)) arch = 'arm64';
  if (/x86_64|amd64/i.test(linuxIdentity)) arch = 'amd64';
 }

 // The legacy macOS user agent reports an Intel Mac and a capped OS version
 // even on Apple silicon. Use the explicit version hint or leave it unknown.
 const reportedVersion = hints?.platformVersion;
 let version = null;
 if (/^[1-9][0-9]*(\.[0-9]+){0,2}$/.test(reportedVersion || '')) {
  const major = Number(reportedVersion.split('.')[0]);
  if (platform === 'darwin') version = reportedVersion.replace(/(?:\.0)+$/, '');
  // Windows uses a platform contract version rather than the product version.
  if (platform === 'windows' && major >= 13) version = '11 或更新版本';
  if (platform === 'windows' && major <= 10) version = '10';
 }
 return {platform, arch, version};
}

function runnerBuildLabel(build) {
 const name = runnerPlatformNames[build.platform];
 const chip = build.platform === 'darwin' ?
  (build.arch === 'arm64' ? 'Apple 芯片（arm64）' : 'Intel 芯片（amd64）') :
  (build.arch === 'arm64' ? 'ARM 64 位（arm64）' : 'Intel / AMD 64 位（amd64）');
 return name + ' · ' + chip + (build.format === 'dmg' ? ' · DMG' : '') +
  (build.minimum_version ? '，需 macOS ' + build.minimum_version + ' 或更新版本' : '');
}

function runnerBuildKey(build) {
 return build.platform + '/' + build.arch;
}

function runnerMeetsMinimum(device, build) {
 if (!build.minimum_version || !device.version) return true;
 const version = device.version.split('.').map(Number);
 const minimum = build.minimum_version.split('.').map(Number);
 for (let part = 0; part < minimum.length; part++) {
  const difference = (version[part] || 0) - minimum[part];
  if (difference !== 0) return difference > 0;
 }
 return true;
}

function recommendRunnerBuild(device, builds) {
 const build = builds.find(entry => entry.platform === device.platform && entry.arch === device.arch);
 return build && runnerMeetsMinimum(device, build) ? build : null;
}
