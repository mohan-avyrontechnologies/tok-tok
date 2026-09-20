// `react-native-worklets/plugin` must stay last — Reanimated's worklets are
// rewritten by it, and anything that runs afterwards sees code it cannot
// transform.
module.exports = function (api) {
  api.cache(true);
  return {
    presets: [['babel-preset-expo', { jsxImportSource: 'react' }]],
    plugins: ['react-native-worklets/plugin'],
  };
};
