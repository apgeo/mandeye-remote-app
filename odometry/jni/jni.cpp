// What Kotlin may call, see Native.kt. Texts are JSON, messages are bytes; nothing else crosses the border.
#include "trial.h"

#include <cstring>
#include <jni.h>

namespace
{
using live::Live;
using live::Trial;

std::string text(JNIEnv* env, jbyteArray a)
{
    std::string s(env->GetArrayLength(a), '\0');
    env->GetByteArrayRegion(a, 0, static_cast<jsize>(s.size()), reinterpret_cast<jbyte*>(s.data()));
    return s;
}

jbyteArray bytes(JNIEnv* env, const void* data, size_t size)
{
    jbyteArray a = env->NewByteArray(static_cast<jsize>(size));
    if (a)
        env->SetByteArrayRegion(a, 0, static_cast<jsize>(size), static_cast<const jbyte*>(data));
    return a;
}

jbyteArray bytes(JNIEnv* env, const std::string& s)
{
    return bytes(env, s.data(), s.size());
}

//! A C++ exception must not leave through Java's stack.
template<typename F>
auto guarded(JNIEnv* env, F f) -> decltype(f())
{
    try
    {
        return f();
    } catch (const std::exception& e)
    {
        env->ThrowNew(env->FindClass("java/lang/IllegalArgumentException"), e.what());
    } catch (...)
    {
        env->ThrowNew(env->FindClass("java/lang/IllegalStateException"), "calculation failed");
    }
    return decltype(f())();
}

template<typename T>
T& of(jlong handle)
{
    return *reinterpret_cast<T*>(handle);
}
} // namespace

#define NATIVE(result, name) extern "C" JNIEXPORT result JNICALL Java_io_github_apgeo_scannerlink_Native_##name

NATIVE(jbyteArray, settings)(JNIEnv* env, jobject, jbyteArray changes)
{
    return guarded(env, [&] { return bytes(env, live::Settings(text(env, changes)).all().dump(2)); });
}

NATIVE(jdouble, finestThinning)(JNIEnv* env, jobject, jbyteArray changes)
{
    return guarded(env, [&] { return static_cast<jdouble>(live::Settings(text(env, changes)).finest_thinning()); });
}

NATIVE(jlong, create)(JNIEnv* env, jobject, jbyteArray changes)
{
    return guarded(env, [&] { return reinterpret_cast<jlong>(new Live(live::Settings(text(env, changes)))); });
}

NATIVE(void, destroy)(JNIEnv*, jobject, jlong handle)
{
    delete reinterpret_cast<Live*>(handle);
}

NATIVE(void, add)(JNIEnv* env, jobject, jlong handle, jbyteArray message, jdouble waiting)
{
    guarded(env, [&]
            {
                const std::string m = text(env, message);
                of<Live>(handle).add(reinterpret_cast<const uint8_t*>(m.data()), m.size(), waiting);
            });
}

NATIVE(void, scanner)(JNIEnv* env, jobject, jlong handle, jbyteArray message)
{
    const std::string m = text(env, message);
    if (m.size() != 56 || m.compare(0, 4, "MPP1"))
        return; // points and new maps of the scanner are of no use here
    int64_t t;
    uint32_t status;
    float v[7];
    std::memcpy(&t, m.data() + 8, sizeof t);
    std::memcpy(&status, m.data() + 16, sizeof status);
    std::memcpy(v, m.data() + 24, sizeof v);
    guarded(env, [&] { of<Live>(handle).scanner(t, v, v + 3, status == 1); });
}

NATIVE(void, heat)(JNIEnv*, jobject, jlong handle, jint status)
{
    of<Live>(handle).heat(status);
}

NATIVE(void, loop)(JNIEnv* env, jobject, jlong handle, jint what)
{
    guarded(env, [&] { of<Live>(handle).loop(static_cast<Live::Loop>(what)); });
}

NATIVE(void, earlier)(JNIEnv* env, jobject, jlong handle, jbyteArray map)
{
    guarded(env, [&]
            {
                const std::string m = text(env, map);
                of<Live>(handle).earlier(reinterpret_cast<const uint8_t*>(m.data()), m.size());
            });
}

NATIVE(jbyteArray, kept)(JNIEnv* env, jobject, jlong handle)
{
    return guarded(env, [&]
                   {
                       const auto m = of<Live>(handle).kept();
                       return bytes(env, m.data(), m.size());
                   });
}

NATIVE(jbyteArray, moved)(JNIEnv* env, jobject, jlong handle, jbyteArray places)
{
    return guarded(env, [&] { return bytes(env, of<Live>(handle).moved(text(env, places))); });
}

NATIVE(jbyteArray, messages)(JNIEnv* env, jobject, jlong handle)
{
    const auto m = of<Live>(handle).take_messages();
    return bytes(env, m.data(), m.size());
}

NATIVE(jbyteArray, events)(JNIEnv* env, jobject, jlong handle)
{
    return guarded(env, [&] { return bytes(env, of<Live>(handle).take_events()); });
}

NATIVE(jbyteArray, numbers)(JNIEnv* env, jobject, jlong handle)
{
    return guarded(env, [&] { return bytes(env, of<Live>(handle).numbers()); });
}

NATIVE(jlong, trialCreate)(JNIEnv* env, jobject, jbyteArray changes)
{
    return guarded(env, [&] { return reinterpret_cast<jlong>(new Trial(text(env, changes))); });
}

NATIVE(void, trialDestroy)(JNIEnv*, jobject, jlong handle)
{
    delete reinterpret_cast<Trial*>(handle);
}

NATIVE(void, trialPrepare)(JNIEnv* env, jobject, jlong handle, jint threads)
{
    guarded(env, [&] { of<Trial>(handle).prepare(threads); });
}

NATIVE(jfloat, trialProgress)(JNIEnv*, jobject, jlong handle)
{
    return of<Trial>(handle).progress();
}

NATIVE(void, trialStop)(JNIEnv*, jobject, jlong handle)
{
    of<Trial>(handle).stop();
}

NATIVE(jbyteArray, trialRace)(JNIEnv* env, jobject, jlong handle, jbyteArray preset, jdouble seconds)
{
    return guarded(env, [&] { return bytes(env, of<Trial>(handle).race(text(env, preset), seconds)); });
}

NATIVE(jbyteArray, trialChamber)(JNIEnv* env, jobject, jlong handle, jbyteArray preset, jdouble seconds, jint threads)
{
    return guarded(env, [&] { return bytes(env, of<Trial>(handle).chamber(text(env, preset), seconds, threads)); });
}

NATIVE(jbyteArray, trialPace)(JNIEnv* env, jobject, jlong handle, jbyteArray preset, jdouble seconds, jint heat)
{
    return guarded(env, [&] { return bytes(env, of<Trial>(handle).pace(text(env, preset), seconds, heat)); });
}

NATIVE(jbyteArray, trialTotal)(JNIEnv* env, jobject, jlong handle)
{
    return guarded(env, [&] { return bytes(env, of<Trial>(handle).total()); });
}
