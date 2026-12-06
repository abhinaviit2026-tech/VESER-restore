# Keep Socket.IO client classes
-keep class io.socket.** { *; }
-keep class okhttp3.** { *; }
-keep class retrofit2.** { *; }
-dontwarn okhttp3.**
-dontwarn retrofit2.**

# Keep data models (used with Gson)
-keep class com.hedremo.jarvisremote.model.** { *; }

# Keep Kotlin coroutines
-keepclassmembers class kotlinx.coroutines.** { *; }
-dontwarn kotlinx.coroutines.**

# Keep DataStore
-keep class androidx.datastore.** { *; }