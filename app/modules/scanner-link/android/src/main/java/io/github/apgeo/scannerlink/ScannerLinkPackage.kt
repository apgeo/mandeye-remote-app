package io.github.apgeo.scannerlink

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Bundle
import expo.modules.core.interfaces.Package
import expo.modules.core.interfaces.ReactActivityLifecycleListener

/** Sees what the app was opened with, also while JavaScript is not running yet. */
class ScannerLinkPackage : Package {
  override fun createReactActivityLifecycleListeners(activityContext: Context) = listOf(object : ReactActivityLifecycleListener {
    override fun onCreate(activity: Activity, savedInstanceState: Bundle?) {
      if (savedInstanceState == null) Announcer.opened(activity, activity.intent) // else Android repeats an old one
    }

    override fun onNewIntent(intent: Intent) = false.also { Announcer.opened(activityContext, intent) }
  })
}
