import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.rpk.nammacapture"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.rpk.nammacapture"
        minSdk = 29          // Android 10: scoped storage, MediaRecorder file rollover, physical-camera streams
        targetSdk = 36
        versionCode = 8
        versionName = "0.8.0"
    }

    // One fixed key for every test build, so a new APK installs over the old one as an update. It is the key that
    // signed 0.1.0, kept out of git (keystore/). Without it, as in a fresh clone, builds use this machine's own Android
    // debug key: they install and run, but not over a copy signed with ours.
    val testKey = rootProject.file("keystore/rpk-test.keystore")
    if (testKey.exists()) signingConfigs {
        create("rpkTest") {
            storeFile = testKey
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }
    val testSigning = signingConfigs.findByName("rpkTest") ?: signingConfigs.getByName("debug")

    buildTypes {
        debug {
            applicationIdSuffix = ".preview"
            versionNameSuffix = "-preview"
            signingConfig = testSigning
        }
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            // Sideloaded test builds. Use a proper release key before publishing to a store.
            signingConfig = testSigning
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        buildConfig = true
        compose = true
    }
    packaging {
        resources.excludes += "/META-INF/{AL2.0,LGPL2.1}"
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

// Every dependency is Apache-2.0 (AndroidX / Jetpack Compose). Nothing here talks to the network.
dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2025.06.01")
    implementation(composeBom)
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.1")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.9.1")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    debugImplementation("androidx.compose.ui:ui-tooling")
}

// Test-only (never shipped in the APK): JUnit 4, Eclipse Public License 1.0.
dependencies {
    testImplementation("junit:junit:4.13.2")
}
