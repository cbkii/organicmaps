#pragma once

#include "androidoglcontext.hpp"
#include "app/organicmaps/sdk/core/jni_helper.hpp"
#include "drape/graphics_context_factory.hpp"

#include "base/src_point.hpp"

#include <condition_variable>
#include <mutex>

namespace android
{
class AndroidOGLContextFactory : public dp::GraphicsContextFactory
{
public:
  AndroidOGLContextFactory(JNIEnv * env, jobject jsurface);
  ~AndroidOGLContextFactory();

  bool IsValid() const;
  void SetPresentationHandler(PresentationState::Handler handler) { m_presentation->SetHandler(std::move(handler)); }

  dp::GraphicsContext * GetDrawContext() override;
  dp::GraphicsContext * GetResourcesUploadContext() override;
  bool IsDrawContextCreated() const override;
  bool IsUploadContextCreated() const override;
  void WaitForInitialization(dp::GraphicsContext * context) override;
  void SetPresentAvailable(bool available) override;
  bool ResumePresentation() { return m_presentation->SetAvailable(true); }

  void SetSurface(JNIEnv * env, jobject jsurface);
  void ResetSurface();

  int GetWidth() const;
  int GetHeight() const;
  void UpdateSurfaceSize(int w, int h);

private:
  bool QuerySurfaceSize();

private:
  bool CreateWindowSurface();
  bool CreatePixelbufferSurface();

  std::shared_ptr<PresentationState> m_presentation = std::make_shared<PresentationState>();
  AndroidOGLContext * m_drawContext;
  AndroidOGLContext * m_uploadContext;

  EGLSurface m_windowSurface;
  EGLSurface m_pixelbufferSurface;
  EGLConfig m_config;

  ANativeWindow * m_nativeWindow;
  EGLDisplay m_display;

  int m_surfaceWidth;
  int m_surfaceHeight;

  bool m_windowSurfaceValid;

  bool m_isInitialized = false;
  size_t m_initializationCounter = 0;
  std::condition_variable m_initializationCondition;
  std::mutex m_initializationMutex;
};
}  // namespace android
