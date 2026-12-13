package com.rpk.nammacapture

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.rpk.nammacapture.ui.CaptureScreen
import com.rpk.nammacapture.ui.PermissionScreen
import com.rpk.nammacapture.ui.VerdictScreen
import com.rpk.nammacapture.ui.theme.NammaTheme

class MainActivity : ComponentActivity() {
    private val vm: CaptureViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        setContent { NammaTheme { NammaCaptureApp(vm) } }
    }

    override fun onStart() {
        super.onStart()
        vm.onForeground()
    }

    override fun onStop() {
        vm.onBackground()
        super.onStop()
    }
}

@Composable
private fun NammaCaptureApp(vm: CaptureViewModel) {
    val context = LocalContext.current
    var granted by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
    }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted = it }
    LaunchedEffect(Unit) { if (!granted) launcher.launch(Manifest.permission.CAMERA) }
    // Asked once, after the camera: the pedometer chip tells walking from turning. Declining changes nothing else.
    val steps = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { if (it) vm.onStepPermission() }
    LaunchedEffect(granted) {
        if (granted && vm.shouldAskStepPermission() &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.ACTIVITY_RECOGNITION) != PackageManager.PERMISSION_GRANTED
        ) steps.launch(Manifest.permission.ACTIVITY_RECOGNITION)
    }
    if (!granted) {
        PermissionScreen { launcher.launch(Manifest.permission.CAMERA) }
        return
    }
    val state by vm.state.collectAsStateWithLifecycle()
    val outcome = state.outcome
    if (outcome != null) VerdictScreen(outcome, state.lock?.controls.orEmpty(), onNewCapture = vm::newCapture,
        onRefilm = vm::keepAndRefilm, onDiscard = vm::discardAndRefilm)
    else CaptureScreen(state, vm)
}
