import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.google.devtools.ksp")
    id("com.chaquo.python")
}

val localProperties = Properties().apply {
    val file = rootProject.file("local.properties")
    if (file.exists()) file.inputStream().use { load(it) }
}

// Wi-Bridge relay URL — local-only testing against a plain wi-relay
// instance (see CRITERIA.md §4a). A per-developer setting, not a secret, so
// it's read from the gitignored local.properties rather than checked in.
// Empty by default: with no relay configured, get_default_client() skips it.
val wiBridgeUrl: String = (localProperties.getProperty("wiBridgeUrl") ?: "").trim()

// Wi Control Plane — the real, production default: every install of this
// app is hardwired to the same one pair on the already-deployed
// https://connect.getwi.app (source: wi-control-plane, nested in the
// Wi-Assistant repo). mobileWsToken only grants "ask this pair's desktop a
// question" / "read its status" — never "act as the desktop" — but it is
// still a real standing credential baked into every APK; anyone who
// installs or decompiles the app can use it indefinitely until the pair is
// revoked. Overridable per-developer via local.properties for testing
// against a different pair without touching checked-in source.
val controlPlaneUrl: String = (localProperties.getProperty("controlPlaneUrl") ?: "https://connect.getwi.app").trim()
val controlPlanePairId: String = (localProperties.getProperty("controlPlanePairId") ?: "pair_423f54ff1b1a2c52").trim()
val controlPlaneMobileToken: String = (localProperties.getProperty("controlPlaneMobileToken") ?: "mws_56312545e9c9ae80332fc2d3b04a6060").trim()

android {
    namespace = "com.wi.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.wi.app"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "0.1.0"

        // Chat backend base URL; override with -PwiApiBaseUrl=http://host:port/ (deployed: https://backend-production-7b8e.up.railway.app/)
        buildConfigField("String", "API_BASE_URL", "\"${project.findProperty("wiApiBaseUrl") ?: "https://backend-production-7b8e.up.railway.app/"}\"")

        buildConfigField("String", "WI_BRIDGE_URL", "\"$wiBridgeUrl\"")
        buildConfigField("String", "CONTROL_PLANE_URL", "\"$controlPlaneUrl\"")
        buildConfigField("String", "CONTROL_PLANE_PAIR_ID", "\"$controlPlanePairId\"")
        buildConfigField("String", "CONTROL_PLANE_MOBILE_TOKEN", "\"$controlPlaneMobileToken\"")

        ndk {
            // Keep the ABI list narrow for MVP build size/time; widen before release.
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }
}

chaquopy {
    defaultConfig {
        // Chaquopy 15.x supports Python up to 3.12; this machine's default
        // Python is 3.14 whose bundled pip is incompatible (see vector_store.py
        // docs). Pin the build Python explicitly.
        version = "3.12"
        buildPython("/opt/homebrew/opt/python@3.12/bin/python3.12")
        // No pip dependencies: sqlite-vec has no Android wheel, and the
        // anthropic SDK (jiter) has no Android wheel either — the real-LLM
        // path stays desktop/host-only, and the on-device RAG import path is
        // not active yet (simulated per docs/screens.md §7; revisit when real
        // ingestion lands). Offline mode is the app's default.
        sourceSets {
            getByName("main") {
                // wi_agent lives outside the Android module so it stays a standalone,
                // independently testable Python package per CRITERIA.md §4. Path is relative to
                // this module dir (mobile/android/app) — three levels up reaches the repo root.
                srcDir("../../../applications/wi_agent")
            }
        }
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.09.00"))
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.4")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.4")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.4")
    implementation("androidx.activity:activity-compose:1.9.1")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")

    implementation("androidx.room:room-runtime:2.6.1")
    implementation("androidx.room:room-ktx:2.6.1")
    ksp("androidx.room:room-compiler:2.6.1")

    // GIF playback for the splash screen's transition animation.
    implementation("io.coil-kt:coil-compose:2.6.0")
    implementation("io.coil-kt:coil-gif:2.6.0")

    // Chat backend client (Wi-MVP /api + STOMP via REST polling for MVP).
    implementation("com.squareup.retrofit2:retrofit:2.11.0")
    implementation("com.squareup.retrofit2:converter-moshi:2.11.0")
    implementation("com.squareup.moshi:moshi:1.15.1")
    implementation("com.squareup.moshi:moshi-kotlin:1.15.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.squareup.okhttp3:logging-interceptor:4.12.0")

    // Gmail + Calendar on-device OAuth per gmail-calendar-android-production-plan.md
    implementation("com.google.android.gms:play-services-auth:21.2.0")
    implementation("com.google.android.libraries.identity.googleid:googleid:1.1.1")
    implementation("androidx.credentials:credentials:1.3.0")
    implementation("androidx.credentials:credentials-play-services-auth:1.3.0")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation("androidx.security:security-crypto:1.1.0-alpha06")

    // E2E encryption for direct-chat messages (public-key hybrid encryption).
    implementation("com.google.crypto.tink:tink-android:1.14.1")

    // WebSocket for 2-3 person chatting, offline -> online resync (single server)
    implementation("com.github.NaikSoftware:StompProtocolAndroid:1.6.6")
    implementation("org.java-websocket:Java-WebSocket:1.5.3")
    implementation("io.reactivex.rxjava2:rxjava:2.2.21")
    implementation("io.reactivex.rxjava2:rxandroid:2.1.1")

    debugImplementation("androidx.compose.ui:ui-tooling")
}
