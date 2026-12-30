package trial.vpn;

import android.app.Activity;
import android.content.Intent;
import android.net.VpnService;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;

/** For phone.py: a VPN that swallows everything sent to the addresses in "routes" and that apps may not go around. */
public class TrialVpn extends Activity {
  @Override protected void onCreate(Bundle state) {
    super.onCreate(state);
    if (VpnService.prepare(this) == null) startService(new Intent(this, Tunnel.class).putExtras(getIntent()));
    finish();
  }

  public static class Tunnel extends VpnService {
    private ParcelFileDescriptor tunnel;

    @Override public int onStartCommand(Intent intent, int flags, int id) {
      String[] route = intent.getStringExtra("routes").split("/");
      tunnel = new Builder().setSession("trial").addAddress("100.64.0.2", 32).addRoute(route[0], Integer.parseInt(route[1])).establish();
      return START_NOT_STICKY;
    }
  }
}
