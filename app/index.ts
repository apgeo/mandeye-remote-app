import { registerRootComponent } from 'expo';

import App from './App';
import { Measure } from './src/measure'; // without extension: a browser takes measure.web.tsx

// registerRootComponent calls AppRegistry.registerComponent('main', () => App);
// It also ensures that whether you load the app in Expo Go or in a native build,
// the environment is set up appropriately
registerRootComponent(Measure ?? App);
