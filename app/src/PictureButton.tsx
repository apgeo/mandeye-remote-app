import { CameraView, useCameraPermissions } from 'expo-camera';
import { useRef, useState } from 'react';
import { Modal, StyleSheet, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { Tips } from './icons.tsx';
import { Button, color, s } from './ui.tsx';

/** Takes a picture without leaving the app. In a browser PictureButton.web.tsx takes its place. */
export function PictureButton({ onPicture, onProblem }: { onPicture: (from: string | Blob) => Promise<void>; onProblem: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  const [ready, setReady] = useState(false);
  const [light, setLight] = useState(false);
  const [permission, askPermission] = useCameraPermissions();
  const camera = useRef<CameraView>(null);

  const show = async () => {
    const answer = permission?.granted ? permission : await askPermission();
    if (!answer.granted) return onProblem('Pictures need the camera. Allow it in the settings of Android.');
    setReady(false);
    setOpen(true);
  };
  const take = async () => {
    setReady(false);
    try {
      // Unprocessed is faster; it is turned and made smaller afterwards.
      const taken = await camera.current?.takePictureAsync({ quality: 0.95, skipProcessing: true, shutterSound: false });
      setOpen(false);
      if (taken) await onPicture(taken.uri);
    } catch (e) {
      setOpen(false);
      onProblem(`No picture: ${e instanceof Error ? e.message : String(e)}`);
    }
  };
  return (
    <>
      <Button icon="camera" testID="picture-add" tone="active" label="Picture" onPress={show} />
      <Modal visible={open} animationType="none" onRequestClose={() => setOpen(false)}>
        <SafeAreaProvider>
          <SafeAreaView style={c.screen}>
            <CameraView ref={camera} style={c.screen} enableTorch={light} onCameraReady={() => setReady(true)}
              onMountError={(e) => { setOpen(false); onProblem(`No camera: ${e.message}`); }} />
            <View style={c.below}>
              <Text style={s.dim}>{light ? 'The light stays on until the picture is taken.' : ' '}</Text>
              <Button icon="camera" testID="shutter" big tone="good" label="Take the picture" disabled={!ready} onPress={take} />
              <View style={s.buttons}>
                <Button icon="light" testID="light" tone={light ? 'active' : 'quiet'} label={`Light: ${light ? 'on' : 'off'}`} onPress={() => setLight(!light)} />
                <Button icon="close" testID="camera-cancel" label="Cancel" onPress={() => setOpen(false)} />
              </View>
            </View>
          </SafeAreaView>
          <Tips />
        </SafeAreaProvider>
      </Modal>
    </>
  );
}

const c = StyleSheet.create({ screen: { flex: 1, backgroundColor: color.back }, below: { padding: 16, gap: 12 } });
