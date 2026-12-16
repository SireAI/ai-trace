> Applied only by the Perfetto Heap Graph backend. Original HPROF uses official Shark without these custom rules. See [heap-graph.md](heap-graph.md).

# Activity cleanup compatibility

Source audit: AOSP `android-{10,11,12,13,14,15,16}.0.0_r1` and `android-12.1.0_r1` (SDK29–36). These tags share the cleanup sequence below; this does not validate every maintenance release or OEM fork. Unknown/newer SDKs need another audit before enabling structural verdicts.

| Source | Stable behavior | Detection use |
| --- | --- | --- |
| `Activity.performDestroy` | Sets mDestroyed, destroys Window and platform FragmentManager | Primitive state preferred; validates structural cleanup origin |
| `FragmentManagerImpl.dispatchDestroy` | Clears mHost/mContainer | Require Activity-owned initialized controller/host/manager, excluding unattached initial state |
| `ActivityThread.performDestroyActivity` | Removes token from mActivities after onDestroy | Require complete registry decoding and instance identity, not class-name matching |
| `ActivityThread.handleDestroyActivity` | Clears Activity.mDecor; can preserve Window during relaunch | Positive cleanup evidence; incomplete detach remains unassessed |
| `ViewRootImpl.dispatchDetachedFromWindow` | Clears View parent, mView, AttachInfo.mRootView | Supporting evidence, not an independent Activity-destroy rule |
| `View.dispatchDetachedFromWindow` | Clears mAttachInfo | Require combined Activity cleanup signals |

Sources: use `https://github.com/aosp-mirror/platform_frameworks_base/blob/<tag>/core/java/<path>` with `android/app/{Activity,ActivityThread,FragmentManager}.java` and `android/view/{ViewRootImpl,View}.java`.

Representative Android 16 references:
- [Activity destruction](https://github.com/aosp-mirror/platform_frameworks_base/blob/android-16.0.0_r1/core/java/android/app/Activity.java#L9450)
- [Registry removal and window cleanup](https://github.com/aosp-mirror/platform_frameworks_base/blob/android-16.0.0_r1/core/java/android/app/ActivityThread.java#L6283)
- [FragmentManager cleanup](https://github.com/aosp-mirror/platform_frameworks_base/blob/android-16.0.0_r1/core/java/android/app/FragmentManager.java#L3029)
- [ViewRoot teardown](https://github.com/aosp-mirror/platform_frameworks_base/blob/android-16.0.0_r1/core/java/android/view/ViewRootImpl.java#L6579)

A positive rule plus a complete strong GC-root path establishes destroyed-state retention in the snapshot. It does not measure retention duration or prove the cleanup cause. Inspect alternate holders and teardown timing before prescribing a fix. SDK expansion does not make a single snapshot a persistence test.
