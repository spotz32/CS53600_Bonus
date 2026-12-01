plugins {
    id("com.android.application")
}

android {
    namespace = "edu.purdue.cs536.smartglass.receiver"
    compileSdk = 37

    defaultConfig {
        applicationId = "edu.purdue.cs536.smartglass.receiver"
        minSdk = 26
        targetSdk = 37
        versionCode = 1
        versionName = "0.3.0-partD"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    androidResources {
        noCompress += listOf("task", "bin")
    }
}

dependencies {
    implementation(project(":stream-common"))
    implementation("com.google.mediapipe:tasks-vision:0.10.33")
}

