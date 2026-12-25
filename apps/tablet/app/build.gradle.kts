import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// La firma vive en firma/ (fuera de git si algún día lo hay): así la app se
// puede instalar encima de la anterior desde cualquier PC que tenga la carpeta.
val firma = Properties().apply {
    val f = rootProject.file("firma/firma.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "com.ialab.ialabtablet"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.ialab.ialabtablet"
        minSdk = 24
        targetSdk = 33
        versionCode = 1
        versionName = "1.0"
    }
    signingConfigs {
        create("propia") {
            storeFile = rootProject.file("firma/ialabtablet.jks")
            storePassword = firma.getProperty("clave")
            keyAlias = "ialabtablet"
            keyPassword = firma.getProperty("clave")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            // sin firma/ (quien baja el código) sale firmada con la clave de depuración
            signingConfig = signingConfigs.getByName(if (firma.isEmpty) "debug" else "propia")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    lint {
        checkReleaseBuilds = false
        abortOnError = false
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
}
