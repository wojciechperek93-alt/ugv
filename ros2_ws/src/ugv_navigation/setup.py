from setuptools import setup
from glob import glob
setup(name="ugv_navigation", version="0.2.0",
    packages=["ugv_navigation"] if "ugv_navigation" == "ugv_bridge" else [],
    data_files=[("share/ament_index/resource_index/packages", ["resource/ugv_navigation"]),
                ("share/ugv_navigation", ["package.xml"])] +
               [(f"share/ugv_navigation/{d}", glob(f"{d}/*")) for d in ['config', 'launch']],
    install_requires=["setuptools"], zip_safe=True,
    maintainer="Wojtek", maintainer_email="wojtek@example.invalid",
    description="ugv_navigation", license="MIT",
)
