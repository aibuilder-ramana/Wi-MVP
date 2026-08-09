// Versions below are pinned to known-good releases as of early 2026. Android
// Studio will likely offer an AGP/Gradle/Kotlin upgrade the first time this
// project is opened — accepting it is expected and safe.
plugins {
    id("com.android.application") version "8.6.0" apply false
    id("org.jetbrains.kotlin.android") version "2.0.20" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.0.20" apply false
    id("com.google.devtools.ksp") version "2.0.20-1.0.24" apply false
    id("com.chaquo.python") version "15.0.1" apply false
}
