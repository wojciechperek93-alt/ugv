from setuptools import setup
from glob import glob
setup(name="ugv_description", version="0.2.0",
    packages=["ugv_description"] if "ugv_description" == "ugv_bridge" else [],
    data_files=[("share/ament_index/resource_index/packages", ["resource/ugv_description"]),
                ("share/ugv_description", ["package.xml"])] +
               [(f"share/ugv_description/{d}", glob(f"{d}/*")) for d in ['urdf', 'launch']],
    install_requires=["setuptools"], zip_safe=True,
    maintainer="Wojtek", maintainer_email="wojtek@example.invalid",
    description="ugv_description", license="MIT",
)
