import android.app.UiAutomation;
import android.graphics.Rect;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.BufferedReader;
import java.io.InputStreamReader;

/** Runs in the emulator's shell; for every line on stdin prints what is on the screen, without uiautomator's wait for a still screen.
 * "x1 y1 x2 y2 X1 Y1 X2 Y2" first moves two fingers from the small to the large ones, which `input` cannot do. */
public class ScreenReader {
  public static void main(String[] args) throws Exception {
    Class<?> type = Class.forName("com.android.uiautomator.core.UiAutomationShellWrapper");
    Object wrapper = type.getConstructor().newInstance();
    type.getMethod("connect").invoke(wrapper);
    UiAutomation automation = (UiAutomation) type.getMethod("getUiAutomation").invoke(wrapper);
    BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
    System.out.println("ready");
    for (String line; (line = in.readLine()) != null; ) {
      if (!line.isEmpty()) fingers(automation, java.util.Arrays.stream(line.split(" ")).mapToInt(Integer::parseInt).toArray());
      automation.clearCache();
      StringBuilder out = new StringBuilder();
      add(automation.getRootInActiveWindow(), out);
      System.out.println(out + "end");
    }
    System.exit(0);
  }

  static void fingers(UiAutomation automation, int[] v) throws Exception {
    long down = SystemClock.uptimeMillis();
    MotionEvent.PointerProperties[] who = {new MotionEvent.PointerProperties(), new MotionEvent.PointerProperties()};
    MotionEvent.PointerCoords[] where = {new MotionEvent.PointerCoords(), new MotionEvent.PointerCoords()};
    final int steps = 20, second = 1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT;
    for (int i = -2; i <= steps + 2; i++) {
      float part = Math.min(1f, Math.max(0f, (float) i / steps));
      for (int k = 0; k < 2; k++) {
        who[k].id = k;
        who[k].toolType = MotionEvent.TOOL_TYPE_FINGER;
        where[k].x = v[2 * k] + part * (v[2 * k + 4] - v[2 * k]);
        where[k].y = v[2 * k + 1] + part * (v[2 * k + 5] - v[2 * k + 1]);
        where[k].pressure = where[k].size = 1;
      }
      int action = i == -2 ? MotionEvent.ACTION_DOWN : i == -1 ? MotionEvent.ACTION_POINTER_DOWN | second : i == steps + 1 ? MotionEvent.ACTION_POINTER_UP | second
        : i == steps + 2 ? MotionEvent.ACTION_UP : MotionEvent.ACTION_MOVE;
      int count = i == -2 || i == steps + 2 ? 1 : 2;
      automation.injectInputEvent(MotionEvent.obtain(down, SystemClock.uptimeMillis(), action, count, who, where, 0, 0, 1, 1, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0), true);
      Thread.sleep(16);
    }
  }

  static void add(AccessibilityNodeInfo node, StringBuilder out) {
    if (node == null) return;
    Rect r = new Rect();
    node.getBoundsInScreen(r);
    if (node.isVisibleToUser()) {
      out.append(r.centerX()).append('\t').append(r.centerY()).append('\t').append(node.isEnabled()).append('\t')
        .append(clean(node.getViewIdResourceName())).append('\t').append(clean(node.getContentDescription())).append('\t')
        .append(clean(node.getText())).append('\n');
    }
    for (int i = 0; i < node.getChildCount(); i++) add(node.getChild(i), out);
  }

  static String clean(CharSequence s) {
    return s == null ? "" : s.toString().replace('\n', ' ').replace('\t', ' ');
  }
}
