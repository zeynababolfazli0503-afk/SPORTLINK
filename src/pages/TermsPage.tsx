export function TermsPage() {
  return (
    <>
      <section className="page-intro">
        <div className="container">
          <h1>قوانین استفاده و سیاست حفظ حریم خصوصی</h1>
          <p>چارچوب شفافیت اطلاعات و حریم خصوصی کاربران در نسخه MVP پلتفرم SPORTLINK</p>
        </div>
      </section>

      <div className="container section">
        <article className="card form-stack" style={{ maxWidth: '78ch' }}>
          <section>
            <h2 style={{ fontSize: '1.15rem' }}>۱. محدوده فعالیت و داده‌های نمونه</h2>
            <p style={{ margin: 0 }}>
              در نسخه کنونی (MVP)، دایرکتوری SPORTLINK منحصراً به مجموعه‌های ورزشی شهر مشهد اختصاص دارد. اطلاعات نمایش‌داده‌شده در نسخه نمایشی فرانت‌اند به‌صورت آزمایشی ساختاریافته هستند.
            </p>
          </section>
          <section>
            <h2 style={{ fontSize: '1.15rem' }}>۲. حریم خصوصی کاربران</h2>
            <p style={{ margin: 0 }}>
              پروفایل کاربران خصوصی است و فقط توسط خود کاربر و مدیران مجاز پلتفرم قابل مشاهده است. هویت بازدیدکنندگان صفحات باشگاه هرگز در اختیار مدیران باشگاه‌ها قرار نمی‌گیرد و صرفاً آمار تجمیعی نمایش داده می‌شود.
            </p>
          </section>
          <section>
            <h2 style={{ fontSize: '1.15rem' }}>۳. قوانین انتشار مجموعه‌ها</h2>
            <p style={{ margin: 0 }}>
              تمامی مجموعه‌های ورزشی جدید و تغییرات اطلاعات مهم (نام، آدرس، شماره تماس، قیمت و مدارک هویتی) پس از بررسی و تأیید تیم SPORTLINK منتشر می‌شوند.
            </p>
          </section>
        </article>
      </div>
    </>
  );
}
