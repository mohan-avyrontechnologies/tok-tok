// Metro, taught about the monorepo.
//
// Without this the bundler resolves from `apps/mobile/node_modules` only, and
// the three shared packages — which are symlinks into `packages/` — fail to
// resolve. `watchFolders` puts the workspace root in scope so their TypeScript
// sources are transpiled like any other module, which is what lets the app
// consume the *same* API client and socket contract the web app does rather
// than a copy compiled for it.
//
// `disableHierarchicalLookup` stops Metro walking up into unrelated
// node_modules directories once the explicit paths below are set: with a
// hoisted workspace the same package can otherwise be found twice, and two
// copies of React is a blank screen with a confusing error.
const { getDefaultConfig } = require('expo/metro-config');
const path = require('node:path');

const projectRoot = __dirname;
const workspaceRoot = path.resolve(projectRoot, '../..');

const config = getDefaultConfig(projectRoot);

config.watchFolders = [workspaceRoot];
config.resolver.nodeModulesPaths = [
  path.resolve(projectRoot, 'node_modules'),
  path.resolve(workspaceRoot, 'node_modules'),
];
config.resolver.disableHierarchicalLookup = true;

module.exports = config;
