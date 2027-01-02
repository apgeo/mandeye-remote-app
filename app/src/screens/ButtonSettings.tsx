import { Text } from 'react-native';
import { Button, s } from '../ui.tsx';

export function ButtonSettings({ icons, onIcons }: { icons: boolean; onIcons: (on: boolean) => void }) {
  return (
    <>
      <Text style={s.heading}>Buttons</Text>
      <Button testID="set-icons" label={`Icons instead of words: ${icons ? 'on' : 'off'}`} tone={icons ? 'active' : 'quiet'} onPress={() => onIcons(!icons)} />
      <Text style={s.dim}>Smaller buttons, so that more of the map is seen. Hold one to read what it does; after holding it for a moment, letting go does nothing. Only the large ones, such as Start and Stop, still work then: slide the finger off to leave them alone.</Text>
    </>
  );
}
