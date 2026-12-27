import android.app.UiAutomation;
import android.graphics.Rect;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.BufferedReader;
import java.io.InputStreamReader;

/** Runs in the emulator's shell; for every line on stdin prints what is on the screen, without uiautomator's wait for a still screen. */
public class ScreenReader {
  public static void main(String[] args) throws Exception {
    Class<?> type = Class.forName("com.android.uiautomator.core.UiAutomationShellWrapper");
    Object wrapper = type.getConstructor().newInstance();
    type.getMethod("connect").invoke(wrapper);
    UiAutomation automation = (UiAutomation) type.getMethod("getUiAutomation").invoke(wrapper);
    BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
    System.out.println("ready");
    while (in.readLine() != null) {
      automation.clearCache();
      StringBuilder out = new StringBuilder();
      add(automation.getRootInActiveWindow(), out);
      System.out.println(out + "end");
    }
    System.exit(0);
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
