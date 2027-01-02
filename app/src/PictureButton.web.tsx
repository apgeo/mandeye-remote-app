import { Button } from './ui.tsx';

/** The page has no https, so it cannot show the camera itself; the browser offers its own camera or a file. */
export function PictureButton({ onPicture, onProblem }: { onPicture: (from: string | Blob) => Promise<void>; onProblem: (text: string) => void }) {
  const choose = () => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.setAttribute('capture', 'environment');
    input.onchange = () => {
      const file = input.files?.[0];
      if (file) onPicture(file).catch(() => onProblem('This picture cannot be read.'));
    };
    input.click();
  };
  return <Button icon="camera" testID="picture-add" tone="active" label="Picture" onPress={choose} />;
}
