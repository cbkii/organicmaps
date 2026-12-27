#include "androidoglcontext.hpp"
#include "android_gl_utils.hpp"

#include "base/assert.hpp"
#include "base/logging.hpp"
#include "base/src_point.hpp"

namespace android
{

static EGLint * getContextAttributesList()
{
  static EGLint contextAttrList[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
  return contextAttrList;
}

AndroidOGLContext::AndroidOGLContext(EGLDisplay display, EGLSurface surface, EGLConfig config,
                                     AndroidOGLContext * contextToShareWith,
                                     std::shared_ptr<PresentationState> presentation)
  : m_nativeContext(EGL_NO_CONTEXT)
  , m_surface(surface)
  , m_display(display)
  , m_presentation(std::move(presentation))
{
  ASSERT(m_surface != EGL_NO_SURFACE, ());
  ASSERT(m_display != EGL_NO_DISPLAY, ());

  EGLContext sharedContext = (contextToShareWith == NULL) ? EGL_NO_CONTEXT : contextToShareWith->m_nativeContext;
  m_nativeContext = eglCreateContext(m_display, config, sharedContext, getContextAttributesList());
  CHECK(m_nativeContext != EGL_NO_CONTEXT, ());
}

AndroidOGLContext::~AndroidOGLContext()
{
  // Native context must exist
  if (eglDestroyContext(m_display, m_nativeContext) == EGL_FALSE)
    CHECK_EGL_CALL();
}

void AndroidOGLContext::SetFramebuffer(ref_ptr<dp::BaseFramebuffer> framebuffer)
{
  if (framebuffer)
    framebuffer->Bind();
  else
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
}

void AndroidOGLContext::MakeCurrent()
{
  ASSERT(m_surface != EGL_NO_SURFACE, ());
  if (eglMakeCurrent(m_display, m_surface, m_surface, m_nativeContext) == EGL_FALSE)
    CHECK_EGL_CALL();
}

void AndroidOGLContext::DoneCurrent()
{
  ClearCurrent();
}

void AndroidOGLContext::ClearCurrent()
{
  if (eglMakeCurrent(m_display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) == EGL_FALSE)
    CHECK_EGL_CALL();
}

void AndroidOGLContext::SetRenderingEnabled(bool enabled)
{
  if (enabled)
    MakeCurrent();
  else
    ClearCurrent();
}

void AndroidOGLContext::SetPresentAvailable(bool available)
{
  if (m_presentation)
    m_presentation->SetAvailable(available);
}

bool AndroidOGLContext::Validate()
{
  if (IsPresentationSuspended())
    return false;
  return eglGetCurrentDisplay() != EGL_NO_DISPLAY && eglGetCurrentSurface(EGL_DRAW) != EGL_NO_SURFACE &&
         eglGetCurrentContext() != EGL_NO_CONTEXT;
}

bool AndroidOGLContext::BeginRendering()
{
  if (IsPresentationSuspended())
    return false;
  m_frameGeneration = m_presentation ? m_presentation->BeginFrame() : 0;
  return true;
}

void AndroidOGLContext::Present()
{
  Swap(true /* scene */);
}

void AndroidOGLContext::PresentEmpty()
{
  Swap(false /* scene */);
}

void AndroidOGLContext::Swap(bool scene)
{
  if (IsPresentationSuspended())
    return;
  ASSERT(m_surface != EGL_NO_SURFACE, ());
  if (eglSwapBuffers(m_display, m_surface) == EGL_FALSE)
  {
    if (m_presentation)
      m_presentation->Presented(false, m_frameGeneration);
    EGLint const error = CheckEGL(SRC());
    // Do not repeatedly submit to an invalid native window. Preserve navigation
    // and wait for the existing detach/attach owner to provide a new surface.
    if (error == EGL_BAD_SURFACE || error == EGL_BAD_NATIVE_WINDOW || error == EGL_BAD_CURRENT_SURFACE)
      m_surfaceValid = false;
  }
  else if (m_presentation)
    m_presentation->Presented(scene, m_frameGeneration);
}

void AndroidOGLContext::SetSurface(EGLSurface surface)
{
  m_surface = surface;
  ASSERT(m_surface != EGL_NO_SURFACE, ());
  m_surfaceValid = true;
}

void AndroidOGLContext::ResetSurface()
{
  m_surfaceValid = false;
  m_surface = EGL_NO_SURFACE;
}
}  // namespace android
