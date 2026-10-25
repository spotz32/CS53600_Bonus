plugins {
    id("com.android.application")
}

android {
    namespace = "edu.purdue.cs536.smartglass.sender"
    compileSdk = 37

    defaultConfig {
        applicationId = "edu.purdue.cs536.smartglass.sender"
        minSdk = 26
        targetSdk = 37
        versionCode = 1
        versionName = "0.2.0"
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
}

dependencies {
    implementation(project(":stream-common"))
}

