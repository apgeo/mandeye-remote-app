import { Text, View } from 'react-native';
import { Button, Card, s } from '../ui.tsx';
import type { Info } from '../view.ts';
import { LogsScreen } from './LogsScreen.tsx';
import { StatisticsScreen } from './StatisticsScreen.tsx';
import type { Tool, ToolProps } from './SwitchCard.tsx';

export const ToolScreen = ({ tool, ...p }: ToolProps & { tool: Tool }) => (tool === 'logs' ? <LogsScreen {...p} /> : <StatisticsScreen {...p} />);

/** Two buttons in the settings. The scanner says what it can do; one that says nothing of it has older software. */
export function ScannerTools({ info, online, onOpen }: { info: Info | null; online: boolean; onOpen: (tool: Tool) => void }) {
  const can = (tool: Tool) => online && !!info?.can?.includes(tool);
  const old = online && info && !(info.can?.includes('statistics'));
  return (
    <Card>
      <View style={s.buttons}>
        <Button testID="statistics" label="Statistics" disabled={!can('statistics')} onPress={() => onOpen('statistics')} />
        <Button testID="logs" label="Logs" disabled={!can('logs')} onPress={() => onOpen('logs')} />
      </View>
      <Text testID="tools-hint" style={s.dim}>
        {!online ? 'What the scanner is doing, and what happened on it. This needs a connection to it.'
          : old ? 'The software on this scanner is too old for this. Install the newer one on the scanner first.'
            : info && !can('logs') ? 'This scanner has no log that can be read.' : 'What the scanner is doing, and what happened on it. It reads this only while you look.'}
      </Text>
    </Card>
  );
}
